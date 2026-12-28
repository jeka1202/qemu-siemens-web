#!/usr/bin/env python3
"""Isolated, hash-pinned C60 FW27 diagnostic. Report only non-identity status."""
import argparse, json, pathlib, re, subprocess, sys, tempfile, time
from c60_identity_boot import (sha, EXPECTED, SERVICE, OFFSET, QMP, qtest,
                               port, connect_tcp, rsp, read_mem, keypad_path)

def stage(binary, board, flash, otp=None, secsi_alias=False, trace_post_boot=False, trace_timer_writes=False, trace_dsp_writes=False, trace_radio_branch=False, hold_key_after_validation=0.0, trace_tpu_writes=False, trace_prevalidation=False, trace_tpu_handler=False, icount_shift=None, icount_sleep_off=False, trace_final_status=False, trace_serial_irq=False, trace_serial_branch=False, ssc_clock_multiplier=1, trace_busy_checks=False, ssc_field2_divisor=4, trace_pmic_edges=False, no_pause_capture=False, trace_watchdog=False, trace_panic=False, trace_b102_flow=False, trace_dsp_poll=False):
    result={"validation_reached":False,"frames":[],"effective_icount_shift":icount_shift,"effective_icount_sleep_off":icount_sleep_off,"effective_ssc_clock_multiplier":ssc_clock_multiplier,"effective_ssc_field2_divisor":ssc_field2_divisor,"no_pause_capture":no_pause_capture}
    recovered=None
    with tempfile.TemporaryDirectory() as d:
        root=pathlib.Path(d)
        cfg=root/"board.toml"
        props="vid = 0x0001, pid = 0x227e, pid2 = 0x2212, pid3 = 0x2200, c166-byte-writes = true"
        if secsi_alias:props+=', c166-secsi-read-alias = true'
        if otp is not None:
            assert len(otp)==256
            props+=', otp1-data = "'+otp.hex()+'"'
        cfg.write_text(board.read_text(encoding="utf-8")+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = {"""+props+"""}
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..22]" = "A[1..23]", "DQ[0..15]" = "D[0..15]" }
""",encoding="utf-8")
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=flash",
             "-blockdev","driver=raw,node-name=flash,read-only=on,file.driver=file,file.filename="+str(flash.resolve()),
             "-display","none","-serial","none","-monitor","none","-S","-nic","none",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-gdb",f"tcp:127.0.0.1:{gp}",
             "-qtest-log","NUL"]
        if icount_shift is not None:
            cmd+=["-accel","tcg,thread=single","-icount",f"shift={icount_shift},align=off,sleep={'off' if icount_sleep_off else 'on'}"]
        if ssc_clock_multiplier!=1:cmd+=["-global",f"pmb7850-cgu.ssc-clock-multiplier={ssc_clock_multiplier}"]
        if ssc_field2_divisor!=4:cmd+=["-global",f"pmb7850-cgu.ssc-field2-divisor={ssc_field2_divisor}"]
        if trace_b102_flow:cmd+=["-dfilter","0xb52000..0xb53400"]
        debug=root/"guest-private.log"
        if trace_post_boot or trace_prevalidation or trace_tpu_handler:
            cmd+=["-d","int,guest_errors,unimp","-D",str(debug),"-debug-channels","log=cfi-flash,d0950,s1d15g14,pmb7850-mailbox,io=pmb7850-ssc,pmb7850-port"+(",c166-unknown,ifx16-module" if trace_b102_flow else "")+",time=on"]
        p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                q=QMP(qs);t=qtest(ts);gs.settimeout(15)
                path=keypad_path(q)
                q.call("qom-set",{"path":path,"property":"power-key","value":True})
                def pc():return int.from_bytes(bytes.fromhex(rsp(gs,"g"))[32:36],"little")
                def reg(name):
                    m=re.search(r"\b"+name+r"\s*=([0-9a-f]+)",q.hmp("info registers"),re.I)
                    return int(m.group(1),16)
                def stop_at(addr):
                    assert rsp(gs,f"Z0,{addr:x},2")=="OK"
                    stop=rsp(gs,"c")
                    result["break_stop_kind"]=stop[:1]
                    if stop.startswith("T"):
                        result["break_stop_pc"]=hex(pc())
                        result["break_cc7_status"]=t("readw 0xfe8e")
                    assert stop.startswith("T") and pc()==addr
                    assert rsp(gs,f"z0,{addr:x},2")=="OK"
                watched=(0xe806,) if trace_dsp_writes else (0xff42,0xff62,0xffc8,0xfe42)
                if trace_tpu_writes:watched=(0xe000,0xf186,0xf18e)
                if trace_prevalidation or trace_final_status:watched=(0xfe8e,)
                def width(a):return 0x100 if a==0xe000 else 2
                def snap():
                    values={hex(a):t(f"readw 0x{a:x}") for a in watched if a!=0xe000}
                    if trace_dsp_writes:
                        v=int(values["0xe806"].split()[1],16)
                        known={0,1,3,4,8,10,11,0x1203,0x4180,0x41c0,0x5e7a,0x5e01,0x2a23,0x5e00}
                        values["0xe806"]=hex(v) if (v&0x7fff) in known else "other command"
                    return values
                def watch_until(target=None):
                    # Known public MMIO status only: never print GDB memory/register packet contents.
                    if target is not None:assert rsp(gs,f"Z0,{target:x},2")=="OK"
                    for a in watched:assert rsp(gs,f"Z2,{a:x},{width(a):x}")=="OK"
                    rows=result.setdefault("tpu_writes" if trace_tpu_writes else ("dsp_writes" if trace_dsp_writes else "timer_writes"),[])
                    try:
                        for _ in range(250):
                            stop=rsp(gs,"c")
                            at=pc()
                            if target is not None and at==target:return True
                            if not stop.startswith("T"):break
                            before=snap()
                            timing_source=None
                            if trace_tpu_writes:
                                source_reg={0x8e4fa8:"R12",0x8e4fb6:"R13",0x8e4fce:"R15",0x8e4fe8:"R12",0x8e4fee:"R13",0x8e4440:"R12",0x8e4e20:"R13",0x8e4e54:"R12",0x8e4daa:"R12"}.get(at)
                                if source_reg and at!=0x8e4440:timing_source=reg(source_reg)
                            for a in watched:assert rsp(gs,f"z2,{a:x},{width(a):x}")=="OK"
                            rsp(gs,"s")
                            after=snap()
                            row={"pc":hex(at),"before":before,"after":after}
                            if timing_source is not None:row["timing_register_input"]=hex(timing_source)
                            m=re.search(r"watch:([0-9a-fA-F]+)",stop)
                            if m:row["watched_address"]=hex(int(m.group(1),16))
                            rows.append(row)
                            for a in watched:assert rsp(gs,f"Z2,{a:x},{width(a):x}")=="OK"
                            if trace_final_status and target is None and int(after["0xfe8e"].split()[1],16)==0xd2c0:
                                result["d2c0_reached"]=True;return True
                    except Exception as e:result["watch_error_type"]=type(e).__name__
                    finally:
                        try:
                            for a in watched:rsp(gs,f"z2,{a:x},{width(a):x}")
                            if target is not None:rsp(gs,f"z0,{target:x},2")
                        except Exception:pass
                    return False
                radio_sites=(0x811690,0x81169c,0x8116ac,0x8116c4,0x8113a0,0x8113b8,0x8113bc,0x8111d0)
                if trace_tpu_handler:radio_sites=(0x876a6c,0x876a7a,0x876a96,0x876b40,0x876b4a,0x876b58,0x876b6c,0x876b74)
                def branch_until(target=None):
                    sites=set(radio_sites)
                    if target is not None:sites.add(target)
                    for a in sites:assert rsp(gs,f"Z0,{a:x},2")=="OK"
                    rows=result.setdefault("tpu_handler_status" if trace_tpu_handler else "radio_branch_status",[])
                    try:
                        for _ in range(120):
                            stop=rsp(gs,"c")
                            at=pc()
                            if target is not None and at==target:return True
                            if not stop.startswith("T") or at not in sites:break
                            row={"pc":hex(at)}
                            if trace_tpu_handler:
                                row["sampled_counter"]=reg("R5")
                                if at not in (0x876a6c,0x876b40):row["sampled_compare"]=reg("R4")
                                row["timer_status"]={hex(a):t(f"readw 0x{a:x}") for a in (0xe020,0xe022,0xe024,0xe026,0xe034,0xe048,0xe060,0xf186,0xf18e)}
                            if at==0x811690:row["classification_status"]=reg("R4")
                            if at==0x81169c:row["classification_status"]=reg("R8")
                            if at==0x8113a0:row["disable_mode"]=reg("R12")
                            if at==0x8113b8:row["disable_mode"]=reg("R8")
                            if at==0x8113a0:
                                # A near CALL return IP in the known executable segment, no stack dump.
                                sp=reg("SP")
                                ip=int.from_bytes(read_mem(t,sp,2),"little")
                                row["near_return_pc"]=hex((at&0xff0000)|ip)
                            rows.append(row)
                            for a in sites:assert rsp(gs,f"z0,{a:x},2")=="OK"
                            rsp(gs,"s")
                            for a in sites:assert rsp(gs,f"Z0,{a:x},2")=="OK"
                    except Exception as e:result["branch_error_type"]=type(e).__name__
                    finally:
                        try:
                            for a in sites:rsp(gs,f"z0,{a:x},2")
                        except Exception:pass
                    return False
                if otp is None:
                    if trace_tpu_handler:
                        assert branch_until(0xce84c6)
                    elif trace_prevalidation:
                        assert watch_until(0xce84c6)
                    else:stop_at(0xce84c6)
                    result["validation_reached"]=True
                    result["decode_status"]=reg("R4")
                    assert result["decode_status"]==0
                    # Stack buffer used by original comparison; DPP1 is explicit at CE84BE.
                    page=int(t("readw 0xfe02").split()[1],16)
                    addr=page*0x4000+(reg("R0")&0x3fff)
                    data=read_mem(t,addr,8)
                    digits=[n for b in data[:7] for n in (b&15,b>>4)]
                    total=sum(n if i%2==0 else (2*n)//10+(2*n)%10 for i,n in enumerate(digits))
                    result["valid_original_format"]=(all(n<=9 for n in digits) and (data[7]&15)==0
                                                    and data[7]>>4==(-total)%10)
                    if result["valid_original_format"]:
                        # Virtual flash only, unmodified firmware, no physical device or network.
                        tmp=bytearray([255]*256);tmp[0x10:0x17]=data[:7]
                        recovered=bytes(tmp)
                else:
                    if trace_radio_branch or trace_tpu_handler:
                        assert branch_until(0xce84c6)
                    elif trace_timer_writes or trace_dsp_writes or trace_tpu_writes or trace_prevalidation:
                        assert watch_until(0xce84c6)
                    else:stop_at(0xce84c6)
                    result["decode_status"]=reg("R4")
                    page=int(t("readw 0xfe02").split()[1],16)
                    dest=page*0x4000+(reg("R0")&0x3fff)
                    source=reg("R9")*0x4000+(reg("R8")&0x3fff)
                    a=read_mem(t,dest,8)
                    b=read_mem(t,source,8)
                    result["eeprom_matches_supplied"]=a[:7]==otp[0x10:0x17]
                    result["guest_flash_buffer_matches_supplied"]=b[:7]==otp[0x10:0x17]
                    result["guest_flash_buffer_erased"]=b[:7]==b"\xff"*7
                    result["guest_checksum_matches"]=a[7]==b[7]
                    result["otp_property_loaded"]=q.call("qom-get",{"path":"/machine/peripheral/FLASH0","property":"otp1-data"})==otp.hex()
                    # Compare the genuine firmware buffers; don't perturb bus command state.
                    stop_at(0xce84ea)
                    result["validation_reached"]=True
                    result["comparison_status"]=reg("R4")
                    stop_at(0xac4840)
                    result["caller_status"]=reg("R4")
                    released=hold_key_after_validation<=0
                    if released:q.call("qom-set",{"path":path,"property":"power-key","value":False})
                    if trace_radio_branch:
                        branch_until()
                        q.call("quit")
                        return result,recovered
                    if trace_dsp_poll:
                        # Actual previously observed pulse and original wait/exit addresses.
                        # Only known DSP hardware controls; no mailbox payload or RAM contents.
                        sites={0x876472,0x876476,0xb53178,0xb53198,0xb53318,0xb53326}
                        rows=result.setdefault("dsp_poll_status",[])
                        for ip in sites:assert rsp(gs,f"Z0,{ip:x},2")=="OK"
                        try:
                            for _ in range(len(sites)):
                                st=rsp(gs,"c");at=pc()
                                if not st.startswith("T") or at not in sites:break
                                d=re.search(r"C166DIAG .*?virtual_ns=(-?\d+)",q.hmp("info registers"))
                                command=int(t("readw 0xe806").split()[1],16)
                                known={0,1,3,4,8,10,11,0x1203,0x4180,0x41c0,0x5e01,0x5e00,0x5e7a,0x2a23}
                                row={"pc":hex(at),"virtual_ns":int(d.group(1)) if d else None,
                                     "pulse":t("readw 0xf1b2"),"select":t("readw 0xef3a"),"busy":t("readw 0xef3e"),
                                     "known_command":hex(command) if (command&0x7fff) in known else "other",
                                     "completion_bit":bool(command&0x8000),"tpu_count":t("readw 0xe034")}
                                rows.append(row);assert rsp(gs,f"z0,{at:x},2")=="OK";sites.remove(at)
                                if at==0xb53326:break
                        except Exception as e:result["dsp_poll_error"]=type(e).__name__
                        finally:
                            for ip in sites:
                                try:rsp(gs,f"z0,{ip:x},2")
                                except Exception:pass
                        q.call("quit");return result,recovered
                    if trace_b102_flow:
                        # Narrow actual executed-TB PC trace only (no in_asm, registers or bytes).
                        q.hmp("log exec,int,guest_errors,unimp")
                    if trace_panic or trace_b102_flow:
                        # Known original panic routine and software trap vector entries.
                        # Read only CC7 and the architectural saved executable return PC.
                        sites={0xc0,0x1fc,0x861dca,0x861dd0}
                        rows=result.setdefault("panic_entries",[])
                        for ip in sites:assert rsp(gs,f"Z0,{ip:x},2")=="OK"
                        try:
                            for _ in range(len(sites)):
                                st=rsp(gs,"c");at=pc()
                                if not st.startswith("T") or at not in sites:break
                                d=re.search(r"C166DIAG .*?virtual_ns=(-?\d+)",q.hmp("info registers"))
                                row={"pc":hex(at),"cc7":t("readw 0xfe8e"),"psw":hex(reg("PSW")),
                                     "virtual_ns":int(d.group(1)) if d else None,
                                     "t0_status":t("readw 0xff9c")}
                                if at in (0xc0,0x1fc):
                                    # Public virtual hardware memory map only, not guest memory.
                                    row["memory_map"]=[line.strip() for line in q.hmp("info mtree -f").splitlines()
                                        if re.search(r"\b[0-9a-fA-F]{8,16}-[0-9a-fA-F]{8,16}\b",line)
                                        and re.search(r"PSRAM|FLASH0|SRAM|BROM|c166-ebu.window",line,re.I)][:48]
                                    sp=reg("SP")
                                    ret=read_mem(t,sp,4)
                                    addr=int.from_bytes(ret[:2],"little")+(int.from_bytes(ret[2:],"little")<<16)
                                    if 0x800000<=addr<0x1000000 or 0x800<=addr<0x50000:
                                        row["trap_return_pc"]=hex(addr)
                                rows.append(row)
                                assert rsp(gs,f"z0,{at:x},2")=="OK";sites.remove(at)
                                if at==0x861dd0:break
                        except Exception as e:result["panic_trace_error"]=type(e).__name__
                        finally:
                            for ip in sites:
                                try:rsp(gs,f"z0,{ip:x},2")
                                except Exception:pass
                        q.call("quit");return result,recovered
                    if trace_watchdog:
                        # Known watchdog bookkeeping variables from the verified timer paths.
                        # Status only: no arbitrary guest memory or identity.
                        sites={0x838ce6,0x838d18,0x838d58}
                        rows=result.setdefault("watchdog_timing",[])
                        for ip in sites:assert rsp(gs,f"Z0,{ip:x},2")=="OK"
                        try:
                            for _ in range(10):
                                st=rsp(gs,"c");at=pc()
                                if not st.startswith("T") or at not in sites:break
                                d=re.search(r"C166DIAG .*?virtual_ns=(-?\d+)",q.hmp("info registers"))
                                row={"pc":hex(at),"virtual_ns":int(d.group(1)) if d else None,
                                     "counter":int.from_bytes(read_mem(t,0x2fffe,2),"little"),
                                     "reload":int.from_bytes(read_mem(t,0x8443f8,2),"little"),
                                     "tick_shift":int.from_bytes(read_mem(t,0x8443f4,2),"little"),
                                     "service_margin":int.from_bytes(read_mem(t,0x8443fa,2),"little"),
                                     "p4_1":bool(int(t("readw 0xffc8").split()[1],16)&2),
                                     "tpu_count":int(t("readw 0xe034").split()[1],16)}
                                if at==0x838ce6:row["decrement"]=reg("R12")
                                rows.append(row)
                                assert rsp(gs,f"z0,{at:x},2")=="OK"
                                if at==0x838ce6:
                                    sites.remove(at) # one sample; avoid altering every scheduler tick.
                                else:
                                    rsp(gs,"s")
                                    assert rsp(gs,f"Z0,{at:x},2")=="OK"
                        except Exception as e:result["watchdog_trace_error"]=type(e).__name__
                        finally:
                            for ip in sites:
                                try:rsp(gs,f"z0,{ip:x},2")
                                except Exception:pass
                        q.call("quit");return result,recovered
                    if trace_pmic_edges:
                        # Watch only the actual watchdog GPIO data and direction;
                        # log bit 1 and virtual timing, never arbitrary memory.
                        watched=(0xffc8,0xffca)
                        rows=result.setdefault("pmic_gpio_writes",[])
                        def edge_snap():
                            st={hex(a):bool(int(t(f"readw 0x{a:x}").split()[1],16)&2) for a in watched}
                            d=re.search(r"C166DIAG .*?virtual_ns=(-?\d+)",q.hmp("info registers"))
                            if d:st["virtual_ns"]=int(d.group(1))
                            return st
                        for a in watched:assert rsp(gs,f"Z2,{a:x},2")=="OK"
                        try:
                            for _ in range(60):
                                st=rsp(gs,"c")
                                if not st.startswith("T"):break
                                at=pc();before=edge_snap()
                                row={"pc":hex(at),"before":before};rows.append(row)
                                for a in watched:assert rsp(gs,f"z2,{a:x},2")=="OK"
                                rsp(gs,"s");row["after"]=edge_snap()
                                for a in watched:assert rsp(gs,f"Z2,{a:x},2")=="OK"
                        except Exception as e:result["pmic_trace_error"]=type(e).__name__
                        finally:
                            for a in watched:
                                try:rsp(gs,f"z2,{a:x},2")
                                except Exception:pass
                        q.call("quit")
                        return result,recovered
                    if trace_busy_checks:
                        # Exact busy-test branch; R12 is the value actually read from SSC CON.
                        # Rearm at the successor without single stepping each time.
                        checks={0x83c864,0x83c86c,0x83c8a8,0x83c220,0x83c230}
                        armed=set(checks);rows=result.setdefault("busy_checks",[])
                        regs=(0xffb2,0xf180,0xffa8,0xff72,0xfec4,0xfef2,0xe034)
                        for ip in armed:assert rsp(gs,f"Z0,{ip:x},2")=="OK"
                        for _ in range(24):
                            st=rsp(gs,"c");at=pc()
                            if not st.startswith("T") or at not in armed:break
                            row={"pc":hex(at),"psw":hex(reg("PSW")),"status":{hex(a):t(f"readw 0x{a:x}") for a in regs}}
                            if at==0x83c864:row["ssc_busy_as_read_by_guest"]=bool(reg("R12")&0x1000)
                            rows.append(row)
                            assert rsp(gs,f"z0,{at:x},2")=="OK";armed.remove(at)
                            if at in (0x83c220,0x83c230):
                                row["error_status"]=hex(reg("R13"));break
                            for ip in checks-armed-{at}:assert rsp(gs,f"Z0,{ip:x},2")=="OK";armed.add(ip)
                        for ip in armed:rsp(gs,f"z0,{ip:x},2")
                        q.call("quit")
                        return result,recovered
                    if trace_serial_branch:
                        # Existing verified firmware branch locations; stop once at each.
                        # Observe the genuine JBC and signal-return status, never the object contents.
                        sites=set((0x83bfcc,0x83bfd0,0x83bfd2,0x83a0ec,0x83a0fe,0x83bfd6,0x83c860,0x83c864,0x83c86c,0x83c876,0x83c87a,0x83c8a8,0x83c204,0x83c20c,0x83c220,0x83c230))
                        rows=result.setdefault("serial_branch_entries",[])
                        regs=(0xf180,0xffa8,0xff72,0xfec4,0xfef2,0xffb2,0xe034)
                        for ip in sites:assert rsp(gs,f"Z0,{ip:x},2")=="OK"
                        for _ in range(len(sites)):
                            st=rsp(gs,"c");at=pc()
                            if not st.startswith("T") or at not in sites:break
                            row={"pc":hex(at),"psw":hex(reg("PSW")),"status":{hex(a):t(f"readw 0x{a:x}") for a in regs}}
                            if at in (0x83a0fe,0x83c20c):row["returned_zero"]=reg("R4")==0
                            rows.append(row)
                            assert rsp(gs,f"z0,{at:x},2")=="OK";sites.remove(at)
                            if at in (0x83c220,0x83c230):row["error_status"]=hex(reg("R13"));break
                        for ip in sites:rsp(gs,f"z0,{ip:x},2")
                        q.call("quit")
                        return result,recovered
                    if trace_serial_irq:
                        # Observe actual vector entry and the two known error stores.
                        # Preserve original instructions; no injected interrupts or flags.
                        sites=(0x130,0xb4,0x83c220,0x83c230)
                        rows=result.setdefault("serial_irq_entries",[])
                        regs=(0xf180,0xffa8,0xff72,0xfec4,0xfef2,0xffb2,0xe034)
                        for ip in sites:assert rsp(gs,f"Z0,{ip:x},2")=="OK"
                        for _ in range(20):
                            st=rsp(gs,"c");at=pc()
                            if not st.startswith("T") or at not in sites:break
                            row={"pc":hex(at),"psw":hex(reg("PSW")),"status":{hex(a):t(f"readw 0x{a:x}") for a in regs}}
                            rows.append(row)
                            if at in (0x83c220,0x83c230):
                                row["error_status"]=hex(reg("R13"));break
                            for ip in sites:assert rsp(gs,f"z0,{ip:x},2")=="OK"
                            rsp(gs,"s");row["next_pc"]=hex(pc())
                            for ip in sites:assert rsp(gs,f"Z0,{ip:x},2")=="OK"
                        for ip in sites:rsp(gs,f"z0,{ip:x},2")
                        q.call("quit")
                        return result,recovered
                    if trace_final_status:
                        # Two known firmware error stores. Report only reason flags and executable caller.
                        sites=(0x83c220,0x83c230)
                        for ip in sites:assert rsp(gs,f"Z0,{ip:x},2")=="OK"
                        st=rsp(gs,"c")
                        at=pc()
                        result["d2c0_break"]={"hit":st.startswith("T") and at in sites,"pc":hex(at)}
                        if at in sites:
                            result["d2c0_break"]["error_status"]=hex(reg("R13"))
                            result["d2c0_break"]["reason_zero"]=reg("R4")==0
                            result["d2c0_break"]["psw"]=hex(reg("PSW"))
                            result["d2c0_break"]["serial_timer_status"]={hex(a):t(f"readw 0x{a:x}") for a in (0xffb2,0xf0b2,0xff72,0xff74,0xff76,0xf180,0xf0ca,0xf0c8,0xf0b0,0xe034,0xe048,0xff42,0xff62,0xfec4,0xfef2,0xfed4,0xffa8,0xffba,0xf0b4,0xefd0,0xefda)}
                            sp=reg("SP")
                            ret=read_mem(t,sp,4)
                            address=int.from_bytes(ret[:2],"little")+(int.from_bytes(ret[2:],"little")<<16)
                            if 0x800000<=address<0x1000000:
                                result["d2c0_break"]["return_pc"]=hex(address)
                        for ip in sites:rsp(gs,f"z0,{ip:x},2")
                        q.call("quit")
                        return result,recovered
                    if trace_timer_writes or trace_dsp_writes or trace_tpu_writes:
                        watch_until()
                        q.call("quit")
                        return result,recovered
                    rsp(gs,"D")
                    q.call("cont")
                    source_image=flash.read_bytes() if trace_post_boot else b""
                    code_checked=set()
                    elapsed=0.0
                    for delay in (.02,.03,.05,.05,.05,.05,.1,.1,.1,.15,.2,.3,.4,.5,.5,.5,1,2,4,8):
                        time.sleep(delay);elapsed+=delay
                        run_status=q.call("query-status")
                        if not no_pause_capture:q.call("stop")
                        if not released and elapsed>=hold_key_after_validation:
                            q.call("qom-set",{"path":path,"property":"power-key","value":False})
                            released=True;result["key_released_after_validation_wall_s"]=round(elapsed,3)
                        frame=root/"frame.ppm"
                        try:
                            q.call("screendump",{"filename":str(frame),"format":"ppm"})
                            hdr=frame.read_bytes().split(b"\n",3)
                            w,h=map(int,hdr[1].split())
                            colors=len(set(hdr[3][i:i+3] for i in range(0,len(hdr[3]),3)))
                            if no_pause_capture:
                                row={"delay_s":round(elapsed,3),"size":[w,h],"colors":colors,"run_status":run_status.get("status")}
                                if colors==1:row["uniform_rgb"]=list(hdr[3][:3])
                                result["frames"].append(row)
                                continue
                            at=reg("PC")
                            row={"delay_s":round(elapsed,3),"size":[w,h],"colors":colors,"pc":hex(at),"cc7":t("readw 0xfe8e"),"run_status":run_status.get("status")}
                            if colors==1:row["uniform_rgb"]=list(hdr[3][:3])
                            if trace_post_boot:
                                row["cpu_status"]={"psw":hex(reg("PSW")),"sp":hex(reg("SP"))}
                                ds=re.search(r"C166DIAG power=(\d+) halted=(\d+) pending=(\d+) level=(\d+) vector=(\d+) pec=(\d+) hard=(\d+) exit=(\d+) virtual_ns=(-?\d+)",q.hmp("info registers"))
                                if ds:row["cpu_execution_status"]=dict(zip(("power","halted","pending","level","vector","pec","hard","exit","virtual_ns"),map(int,ds.groups())))
                                row["hardware_status"]={hex(a):t(f"readw 0x{a:x}") for a in (0xffae,0xffac,0xff12,0xff0c,0xff14,0xffc8,0xfe50,0xfe52,0xff50,0xff9c,0xe806,0xef3e,0xfe40,0xfe42,0xfe44,0xfe46,0xfe48,0xfe4a,0xff40,0xff42,0xff44,0xff46,0xff48,0xf0c8,0xf0cc,0xf0ce,0xf0d0,0xf0d2,0xf0d4,0xf0d6,0xf1c8,0xf1cc,0xefd6,0xed10,0xf130,0xf038,0xf03a,0xefd4,0xff94,0xff96,0xff98,0xff9a,0xffa0,0xffa2,0xffa4,0xffa6,0xffa8,0xe020,0xe022,0xe024,0xe026,0xe030,0xe034,0xe046,0xe048,0xe060,0xf186,0xf18e,0xfec4,0xfef2,0xfed4,0xff72,0xff74,0xff76,0xf180,0xffb2,0xf0b4,0xffba,0xefd0,0xefda)}
                                if at not in code_checked:
                                    code_checked.add(at)
                                    try:row["previous_instruction_is_c166_idle"]=at>=4 and read_mem(t,0x1000000+at-4,4)==bytes.fromhex("87788787")
                                    except Exception:pass
                                    # Return only offsets of matching executed code in the known input, never bytes.
                                    try:
                                        code=read_mem(t,0x1000000+at,32)
                                        if len(set(code))>=10:
                                            hits=[];start=0
                                            while len(hits)<4:
                                                match=source_image.find(code,start)
                                                if match<0:break
                                                hits.append(hex(match));start=match+1
                                            row["code_origin_candidates"]=hits
                                        else:row["code_origin_low_entropy"]=True
                                    except Exception:row["code_origin_unavailable"]=True
                            result["frames"].append(row)
                        except Exception:result["frames"].append({"capture_failed":True})
                        finally:frame.unlink(missing_ok=True)
                        if q.call("query-status").get("status")=="shutdown":break
                        if not no_pause_capture:q.call("cont")
                q.call("quit")
        except Exception as e:
            result["error_type"]=type(e).__name__
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            if debug.exists():
                # Intentionally retain only tightly matched status/address fields.
                from collections import Counter,deque
                events=Counter();traps=Counter();interrupts=Counter();mailbox=Counter();last=deque(maxlen=40)
                irq_totals=Counter();serial_irqs=deque(maxlen=32);b102_pcs=deque(maxlen=90);unknown_mmio=deque(maxlen=40);b102_mmio=Counter();last_cpu_mmio=deque(maxlen=70);pre_b102_mmio=[]
                lcd_commands=[];ram_active=False;ram_tb_count=0;last_cmd=None;param_left=0;params=[]
                ram_stats=[];ram_bytes=Counter();tb_values=Counter();decoded_aggregate=None
                data_regions=Counter();recent_data_regions=deque(maxlen=36);mailbox_pulses=Counter();recent_pulses=deque(maxlen=30);ssc_controls=Counter();ssc_lengths=Counter();ssc_con=0;ssc_baud=0;ram_times=[];ssc_clocks=[];ssc_ends=[];pmic_gpio=[];last_pmic_gpio={}
                def flush_ram():
                    ram_stats.append({'lcd_data_bytes':sum(ram_bytes.values()),'lcd_distinct_bytes':len(ram_bytes),'lcd_nonzero_bytes':sum(v for k,v in ram_bytes.items() if k), 'ssc_distinct_words':len(tb_values),'ssc_nonzero_words':sum(v for k,v in tb_values.items() if k),'ssc_elapsed_virtual_s':round(ram_times[-1]-ram_times[0],9) if len(ram_times)>1 else None})
                    ram_bytes.clear();tb_values.clear();ram_times.clear()
                with debug.open("r",encoding="utf-8",errors="replace") as stream:
                    for line in stream:
                        region=re.search(r"egold-data-region pc=([0-9a-fA-F]{6}) region=(onchip-io-iram|low-64k|low-1m|1m-2m|2m-3m|3m-8m|8m-16m) rw=([RW])(?: backing=(psram|nor|onchip-ram|ebu-open-bus|unassigned|other-ram|other-mmio))?",line)
                        if region:
                            row=(region.group(1),region.group(2),region.group(3),region.group(4) or "not-resolved");data_regions[row]+=1
                            if not recent_data_regions or recent_data_regions[-1]!=row:recent_data_regions.append(row)
                        if trace_b102_flow:
                            io=re.search(r"egold-io-address pc=([0-9a-fA-F]+) addr=([0-9a-fA-F]+) rw=([RW])",line)
                            if io:
                                site=int(io.group(1),16);addr=int(io.group(2),16);kind=io.group(3)
                                key=(hex(site),hex(addr),kind)
                                if 0xe000<=addr<=0xffff:
                                    if not last_cpu_mmio or last_cpu_mmio[-1]!=key:last_cpu_mmio.append(key)
                                    if 0xb52000<=site<=0xb53400:b102_mmio[key]+=1
                                    if site==0xb53322 and addr==0xfe8e and kind=='W':pre_b102_mmio=list(last_cpu_mmio)
                            m=re.search(r"Trace \d+:.*\[[0-9a-fA-F]+/([0-9a-fA-F]+)/",line)
                            if m:
                                address=int(m.group(1),16)
                                if 0xb52000<=address<=0xb53400 and (not b102_pcs or b102_pcs[-1]!=hex(address)):
                                    b102_pcs.append(hex(address))
                            if "c166-unknown" in line:
                                m=re.search(r"\b(READ|WRITE)\[\d+\].*\b([0-9a-fA-F]{4}):",line)
                                if m:unknown_mmio.append([m.group(1),m.group(2)])
                        m=re.search(r"c166: (trap|interrupt) ([0-9a-f]+) at ([0-9a-f]+)",line,re.I)
                        if m:
                            key=(m.group(2),m.group(3))
                            (traps if m.group(1)=="trap" else interrupts)[key]+=1
                            if m.group(1)=="trap":last.append(["trap",*key])
                            else:
                                irq_totals[key[0]]+=1
                                if key[0] in ("45","46","47","76"):serial_irqs.append([key[0],key[1]])
                        if "[PMIC]" in line:
                            for label in ("power-off, watchdog edge is early","power-off, watchdog timeout","power-off","watchdog edge"):
                                if label in line:
                                    events["PMIC "+label]+=1
                                    stamp=re.search(r"\[\s*([0-9]+\.[0-9]+)\]",line)
                                    last.append(["PMIC",label,stamp.group(1) if stamp else None]);break
                        if "[FLASH0]" in line:
                            for label in ("SecSi sector mode","read array mode","autoselect mode","program","erase","write buffer"):
                                if label in line:events["FLASH "+label]+=1;break
                        m=re.search(r"egold-lcd-aggregate bytes=(\d+) nonzero_bytes=(\d+) pixels=(\d+) nonzero_pixels=(\d+)(?: words12=(\d+))?",line)
                        if m:decoded_aggregate=dict(zip(("bytes","nonzero_bytes","pixels","nonzero_pixels","words12"),(int(x) if x else 0 for x in m.groups())))
                        m=re.search(r"egold-ssc12-clock hz=(\d+) word_ns=(\d+)",line)
                        if m:ssc_clocks.append(dict(zip(("hz","word_ns"),map(int,m.groups()))))
                        m=re.search(r"egold-ssc12-end started=(\d+) completed=(\d+) span_ns=(-?\d+) busy=(\d+) queued=(\d+)",line)
                        if m:ssc_ends.append(dict(zip(("started","completed","span_ns","busy","queued"),map(int,m.groups()))))
                        if "[LCD0]" in line:
                            m=re.search(r"\bWR ([0-9a-fA-F]{2}) cd=1\b",line)
                            if m:
                                cmd=int(m.group(1),16)
                                if ram_active:
                                    events["SSC TB writes during RAM command"]+=ram_tb_count
                                    flush_ram()
                                    ram_tb_count=0
                                ram_active=cmd==0x2c
                                last_cmd=cmd
                                param_left={0x2a:2,0x2b:2,0x36:1,0x3a:1}.get(cmd,0)
                                params=[]
                                events["LCD command "+m.group(1).upper()]+=1
                                lcd_commands.append({"command":hex(cmd)})
                            else:
                                d=re.search(r"\bWR ([0-9a-fA-F]{2}) cd=0\b",line)
                                if d and ram_active:ram_bytes[int(d.group(1),16)]+=1
                                if d and param_left:
                                    params.append(int(d.group(1),16));param_left-=1
                                    if not param_left:lcd_commands[-1]["control_params"]=params
                            if "write mode: ram" in line:events["LCD RAM mode enters"]+=1
                            if "write mode: cmd" in line:events["LCD RAM mode exits"]+=1
                            if "reset: released" in line:events["LCD reset released"]+=1
                        if "pmb7850-port" in line:
                            m=re.search(r"WRITE\[\d+\].*\b(FFC8|0EC8|FFCA|0ECA):\s*(?:0x)?([0-9a-fA-F]{1,4})",line,re.I)
                            if m:
                                key="data" if m.group(1).upper() in ("FFC8","0EC8") else "direction"
                                bit=bool(int(m.group(2),16)&2)
                                if last_pmic_gpio.get(key)!=bit:
                                    stamp=re.search(r"\[\s*([0-9]+\.[0-9]+)\]",line)
                                    pmic_gpio.append({"reg":key,"bit1":bit,"virtual_s":float(stamp.group(1)) if stamp else None})
                                    last_pmic_gpio[key]=bit
                        if "pmb7850-ssc" in line:
                            # Known control registers only; no serial data values leave this parser.
                            control=re.search(r"WRITE\[\d+\].*\b(FFB2|0000|F0B4|0002):\s*(?:0x)?([0-9a-fA-F]{1,4})",line,re.I)
                            if control:
                                address=control.group(1).upper();value=int(control.group(2),16)
                                if address in ("FFB2","0000"):ssc_con=value
                                else:ssc_baud=value
                                ssc_controls[(address,hex(value))]+=1
                            tb=re.search(r"WRITE\[\d+\].*\b(?:F0B0|0004):\s*(?:0x)?([0-9a-fA-F]{1,4})?",line,re.I)
                            if tb:
                                events["SSC TB writes total"]+=1
                                if ram_active:
                                    ram_tb_count+=1
                                    stamp=re.search(r"\[\s*([0-9]+\.[0-9]+)\]",line)
                                    if stamp:ram_times.append(float(stamp.group(1)))
                                    ssc_lengths[((ssc_con&15)+1,ssc_baud)]+=1
                                    if tb.group(1):tb_values[int(tb.group(1),16)]+=1
                        if "egold-mailbox-pulse" in line:
                            pulse=re.search(r"egold-mailbox-pulse old=(\d+) new=(\d+) select0=(\d+) busy0=(\d+) done=(\d+)",line)
                            if pulse:
                                state=tuple(map(int,pulse.groups()));mailbox_pulses[state]+=1
                                stamp=re.search(r"\[\s*([0-9]+\.[0-9]+)\]",line)
                                recent_pulses.append({"state":list(state),"virtual_s":float(stamp.group(1)) if stamp else None})
                        if "mailbox" in line:
                            m=re.search(r"unimplemented DSP command ([0-9a-fA-F]{4})\b",line)
                            if m:mailbox[m.group(1)]+=1
                            for label in ("completion","unimplemented","startup mailbox"):
                                if label in line:events["MAILBOX "+label]+=1;break
                if ram_active:
                    events["SSC TB writes during RAM command"]+=ram_tb_count
                    flush_ram()
                result["lcd_ram_aggregate"]=ram_stats
                result["decoded_gram_aggregate"]=decoded_aggregate
                result["ssc_actual_12bit_clocks"]=ssc_clocks[:32];result["ssc_actual_12bit_ends"]=ssc_ends[:32]
                result["pmic_gpio_edges_from_io"]=pmic_gpio[:80]
                result["ssc_control_counts"]=[[a,b,n] for (a,b),n in ssc_controls.most_common(24)]
                result["ssc_ram_transfer_width_baud"]=[[a,b,n] for (a,b),n in ssc_lengths.most_common(12)]
                result["lcd_control_commands"]=lcd_commands[:150]
                result["event_counts"]=dict(events)
                result["b102_data_region_counts"]=[[list(k),v] for k,v in data_regions.most_common(48)]
                result["b102_recent_data_regions"]=list(recent_data_regions)
                result["mailbox_pulse_state_counts"]=[[list(k),v] for k,v in mailbox_pulses.most_common(30)]
                result["mailbox_recent_pulses"]=list(recent_pulses)
                result["unsupported_dsp_command_ids"]=dict(mailbox)
                result["trap_sites"]=[[k[0],k[1],v] for k,v in traps.most_common(30)]
                result["interrupt_sites"]=[[k[0],k[1],v] for k,v in interrupts.most_common(30)]
                result["irq_totals"]=dict(irq_totals)
                result["serial_irq_sequence"]=list(serial_irqs)
                if trace_b102_flow:
                    result["b102_executed_pc_sequence"]=list(b102_pcs)
                    result["last_unknown_mmio_addresses"]=list(unknown_mmio)
                    result["b102_cpu_mmio_counts"]=[[list(k),v] for k,v in b102_mmio.most_common(30)]
                    result["last_cpu_mmio_addresses"]=list(last_cpu_mmio)
                    result["pre_b102_hardware_accesses"]=pre_b102_mmio
                result["last_safe_events"]=list(last)
    return result,recovered

def main():
    p=argparse.ArgumentParser()
    for name in ("qemu","board","fullflash"):p.add_argument(name,type=pathlib.Path)
    p.add_argument("--service",type=pathlib.Path,required=True)
    p.add_argument("--report",type=pathlib.Path,required=True)
    p.add_argument("--secsi-alias",action="store_true")
    p.add_argument("--trace-post-boot",action="store_true")
    p.add_argument("--trace-timer-writes",action="store_true")
    p.add_argument("--trace-dsp-writes",action="store_true")
    p.add_argument("--trace-radio-branch",action="store_true")
    p.add_argument("--hold-key-after-validation",type=float,choices=(0.0,0.5,1.0,1.5),default=0.0)
    p.add_argument("--trace-tpu-writes",action="store_true")
    p.add_argument("--trace-prevalidation",action="store_true")
    p.add_argument("--trace-tpu-handler",action="store_true")
    p.add_argument("--icount-shift",type=int,choices=(5,6,7,8))
    p.add_argument("--icount-sleep-off",action="store_true")
    p.add_argument("--trace-final-status",action="store_true")
    p.add_argument("--trace-serial-irq",action="store_true")
    p.add_argument("--trace-serial-branch",action="store_true")
    p.add_argument("--ssc-clock-multiplier",type=int,choices=(1,2),default=1)
    p.add_argument("--trace-busy-checks",action="store_true")
    p.add_argument("--ssc-field2-divisor",type=int,choices=(2,4),default=4)
    p.add_argument("--trace-pmic-edges",action="store_true")
    p.add_argument("--no-pause-capture",action="store_true")
    p.add_argument("--trace-watchdog",action="store_true")
    p.add_argument("--trace-panic",action="store_true")
    p.add_argument("--trace-b102-flow",action="store_true")
    p.add_argument("--trace-dsp-poll",action="store_true")
    a=p.parse_args()
    original=a.fullflash.read_bytes();vendor=a.service.read_bytes()
    assert len(original)==0xe00000 and sha(original)==EXPECTED
    assert len(vendor)==0x1000000 and sha(vendor)==SERVICE
    candidate=bytearray(b"\xff"*OFFSET+original)
    assert sum(x!=255 and x==y for x,y in zip(vendor[OFFSET:],candidate[OFFSET:]))==sum(x!=255 for x in vendor[OFFSET:])==7290208
    candidate[0x70000:0x80000]=vendor[0x70000:0x80000]
    assert candidate[0x7fffc:0x80000]==b"\xff"*4
    candidate[0x7fffc:0x80000]=bytes.fromhex("fa07f0ff")
    report={"model":"C60 FW27","offline_only":True,"diagnostic_reconstructed_vector":True,"experimental_secsi_alias":a.secsi_alias,"key_hold_after_validation_wall_s":a.hold_key_after_validation,"icount_shift":a.icount_shift,"icount_sleep_off":a.icount_sleep_off,"ssc_clock_multiplier":a.ssc_clock_multiplier,"ssc_field2_divisor":a.ssc_field2_divisor,"no_pause_capture":a.no_pause_capture}
    with tempfile.TemporaryDirectory() as d:
        flash=pathlib.Path(d)/"candidate.bin";flash.write_bytes(candidate)
        result,otp=stage(a.qemu,a.board,flash,secsi_alias=a.secsi_alias,trace_prevalidation=a.trace_prevalidation,trace_post_boot=a.trace_post_boot,trace_tpu_handler=a.trace_tpu_handler,icount_shift=a.icount_shift,icount_sleep_off=a.icount_sleep_off,ssc_clock_multiplier=a.ssc_clock_multiplier,ssc_field2_divisor=a.ssc_field2_divisor)
        report["original"]=result
        if otp is not None:
            report["matched"],_=stage(a.qemu,a.board,flash,otp,secsi_alias=a.secsi_alias,trace_post_boot=a.trace_post_boot,trace_timer_writes=a.trace_timer_writes,trace_dsp_writes=a.trace_dsp_writes,trace_radio_branch=a.trace_radio_branch,hold_key_after_validation=a.hold_key_after_validation,trace_tpu_writes=a.trace_tpu_writes,trace_prevalidation=a.trace_prevalidation,trace_tpu_handler=a.trace_tpu_handler,icount_shift=a.icount_shift,icount_sleep_off=a.icount_sleep_off,trace_final_status=a.trace_final_status,trace_serial_irq=a.trace_serial_irq,trace_serial_branch=a.trace_serial_branch,ssc_clock_multiplier=a.ssc_clock_multiplier,trace_busy_checks=a.trace_busy_checks,ssc_field2_divisor=a.ssc_field2_divisor,trace_pmic_edges=a.trace_pmic_edges,no_pause_capture=a.no_pause_capture,trace_watchdog=a.trace_watchdog,trace_panic=a.trace_panic,trace_b102_flow=a.trace_b102_flow,trace_dsp_poll=a.trace_dsp_poll)
        del otp
    s=json.dumps(report,indent=2)
    a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert report["original"]["validation_reached"],"Diagnostic did not reach validation"
if __name__=="__main__":main()
