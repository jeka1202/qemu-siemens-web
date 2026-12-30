import unittest
from mmio_diff import Access, parse, summary, compare, summarize_model, summarize_provenance, summarize_transactions, summarize_xbus_ram, vector_edge_associations, summarize_ic41_context, associate_caller_edges, compare_paired_first_call, compare_linked_operand, summarize_gpr_window, summarize_pcf8812

def line(ns,pc,addr,width,rw,value):
    return f"egold-mmio ns={ns} pc={pc:x} addr={addr:x} width={width} rw={rw} value={value:x}"

class TestDiff(unittest.TestCase):
    def test_paired_operand(self):
        old=[(0,0x86b0dc,1,10)];new=[(4,0x86b0dc,1,48)]
        observed=(2,0,10,3,0x100,0x100,9,48,3,0x200,0x200,47)
        result=compare_linked_operand(0x86b0dc,[observed],old,new)
        self.assertFalse(result["equal"])
        self.assertEqual(result["earlier_source"]["writer_pc"],"0x100")
        self.assertEqual(result["final_source"]["writer_distance"],1)
        self.assertIsNone(compare_linked_operand(0x86b0dc,[observed,observed],old,new))
        self.assertIsNone(compare_linked_operand(0xdc9e62,[observed],old,new))
        self.assertIsNone(compare_linked_operand(0x86b0dc,[observed],old,[(4,0x86b0dc,1,49)]))

    def test_paired_first_call(self):
        old=[(0,0x86b0be,1,10),(1,0x86b0c4,1,11),(2,0xdc9166,1,12)]
        new=[(4,0x86b0be,1,48),(5,0x86b202,1,49),(6,0xdc9166,1,50)]
        oe=[{"from_tb":"0x86b0be","next_tb":"0x86b0c4","association":"executed_match"}]
        ne=[{"from_tb":"0x86b0be","next_tb":"0x86b202","association":"executed_match"}]
        result=compare_paired_first_call(old,new,oe,ne)
        self.assertTrue(result["serial_linked"])
        self.assertFalse(result["same_path"])
        self.assertEqual(result["common_prefix_entries"],1)
        self.assertEqual(result["first_difference"]["earlier_exit"],oe[0])
        self.assertEqual(result["first_difference"]["final_exit"],ne[0])
        self.assertTrue(compare_paired_first_call(old,old,oe,oe)["same_path"])
        self.assertFalse(compare_paired_first_call(old,[(4,0x86b0be,1,48),(5,0xdc9166,1,51)],oe,ne)["serial_linked"])
        self.assertFalse(compare_paired_first_call(old+[(3,0x86b0be,1,13)],new,oe,ne)["serial_linked"])

    def test_parser_and_poll(self):
        rows=[line(i,0x800000,0xef3e,2,"R",1) for i in range(5)]
        rows += [line(5,0x800000,0xef3e,2,"R",0),line(6,1,0x123,2,"R",0xdead),
                 line(7,1,0xf1b2,3,"W",1),line(8,1,0xf1b2,1,"W",256)]
        events,lost=parse(rows)
        self.assertEqual((len(events),lost),(6,0))
        s=summary(events)
        self.assertEqual(s["poll_candidates"][0]["max_stable_reads"],5)
        self.assertEqual(s["candidate_status_bit_transitions"][0]["count"],1)
        self.assertNotIn("value",s["sites"][0])
    def test_pulse_and_comparison(self):
        a=[Access(0,1,0xef3a,2,"W",1),Access(1,2,0xf1b2,2,"W",0),
           Access(2,2,0xf1b2,2,"W",1),Access(3,3,0xef3e,2,"R",1)]
        self.assertEqual(summary(a)["candidate_request_rising_edges"],1)
        b=a[:3]+[Access(9,4,0xe806,2,"R",0)]
        d=compare(a,b)
        self.assertEqual(d["equal_prefix"],2) # duplicate pulse site collapsed
        self.assertEqual(d["candidate_next"][1],"0xe806")
        self.assertTrue(summary(a,1)["truncated"])
    def test_ic41_pair(self):
        events=[Access(100,1,0xff9a,2,"R",0xc0),Access(110,2,0xff9a,2,"W",0x40),
                Access(120,3,0xf1b2,2,"W",1),Access(197,4,0xf1b2,2,"W",0)]
        c=summary(events)["correlations"]
        self.assertEqual(c["adjacent_pulse_pairs"][0]["min_ns"],77)
        self.assertEqual(c["adjacent_pulse_pairs"][0]["changed_low4_mask"],1)
        self.assertEqual(c["adjacent_pulse_pairs"][0]["nearby_ic41_preceding"],1)
        self.assertEqual(c["ic41_fields"][0]["pending"],1)
    def test_device_callbacks(self):
        r=summarize_model(["egold-mbox-device ns=100 event=accept off=0 select=1 busy=1 done=0 pulse=0",
          "egold-mbox-device ns=120 event=complete off=0 select=1 busy=0 done=1 pulse=1",
          "egold-mbox-device truncated"])
        self.assertEqual(r["events"],2)
        self.assertTrue(r["truncated"])
        self.assertEqual(r["model_transitions"][1]["done"],1)
    def test_provenance(self):
        events=[Access(100,0x9775da,0xf1b2,2,"W",4)]
        r=summarize_provenance([
          "egold-itc41 ns=100 event=ack enabled=1 pending=1 level=5 group=1 pec=0 result=-1",
          "egold-mmio-insn pc=9775da kind=BSET mask=4",
          "egold-mmio-insn pc=9775de kind=BCLR mask=4",
          "egold-itc41 truncated"],events)
        self.assertTrue(r["truncated"])
        self.assertEqual(r["ic41_service"][0]["event"],"ack")
        self.assertEqual(len(r["translated_categories"]),1)
        self.assertEqual(r["translated_categories"][0]["encoded_mask"],4)
    def test_mailbox_route(self):
        r=summarize_provenance([
          "egold-mbox-route ns=100 addr=7fe806 off=0 width=2 rw=W ctx=1 unspecified=0",
          "egold-mbox-route ns=120 addr=ef3e off=4 width=2 rw=R ctx=0 unspecified=1",
          "egold-mbox-route ns=130 addr=7fe806 off=0 width=2 rw=W ctx=1 unspecified=0",
          "egold-mbox-route truncated"],[])["mailbox_routes"]
        self.assertTrue(r["truncated"])
        self.assertEqual(r["events"],3)
        self.assertEqual(r["routes"][0]["cpu_context"],0)
        self.assertEqual(r["routes"][1]["count"],2)
        self.assertEqual(r["routes"][1]["address"],"0x7fe806")
    def test_transactions(self):
        rows=[Access(0,1,0xf1b2,2,"W",0),Access(1,1,0xe806,2,"W",1),
              Access(2,1,0xef3a,2,"W",1),Access(3,1,0xf1b2,2,"W",1),
              Access(4,1,0xef3e,2,"R",1),Access(23,1,0xef3e,2,"R",0),
              Access(24,1,0xe806,2,"R",0x8001),Access(25,1,0xf1b2,2,"W",0),
              Access(26,1,0xe806,2,"W",0),Access(27,1,0xf1b2,2,"W",1),
              Access(28,1,0xef3e,2,"R",0),Access(29,1,0xf1b2,2,"W",0)]
        model={"model_transitions":[{"ns":3,"event":"accept"},{"ns":23,"event":"complete"},
                                    {"ns":26,"event":"complete"}]}
        result=summarize_transactions(rows,model)
        self.assertEqual(result["requests"],2)
        a,b=result["records"]
        self.assertEqual((a["model_outcome"],a["model_completions"],a["completion_bit_reads"]),("accepted",1,1))
        self.assertEqual(a["ambiguous_callbacks"],1)
        self.assertEqual((b["command_flag_class"],b["model_outcome"]),("zero","no_callback"))
        self.assertEqual(result["model_callbacks_in_windows"]["between_windows"],1)
        self.assertNotIn("command_value",a)
    def test_xbus_ram(self):
        events=[Access(0,1,0xf1b2,2,"W",0),Access(100,1,0xf1b2,2,"W",8),
                Access(101,1,0xf1b2,2,"W",0),Access(200,1,0xf1b2,2,"W",8)]
        r=summarize_xbus_ram(["egold-xbus-ram ns=50 off=10 width=2",
             "egold-xbus-ram ns=150 off=11 width=1","egold-xbus-ram ns=160 off=400 width=2"],events)
        self.assertEqual((r["writes"],r["unique_word_offsets"],r["bit3_pulses"]),(2,1,2))
        self.assertEqual(r["writes_between_pulses"]["total"],1)
        self.assertEqual(r["before_first_bit3"],1)
        self.assertEqual(r["after_last_bit3"],0)
    def test_xbus_ordered_signature(self):
        events=[Access(0,1,0xf1b2,2,"W",0),Access(200000,1,0xf1b2,2,"W",8),
                Access(200001,1,0xf1b2,2,"W",0),Access(250000,1,0xf1b2,2,"W",8)]
        r=summarize_xbus_ram(["egold-xbus-ram ns=190000 off=14 width=2",
             "egold-xbus-ram ns=190000 off=10 width=2",
             "egold-xbus-ram ns=240000 off=14 width=2",
             "egold-xbus-ram ns=240000 off=10 width=2"],events)
        self.assertEqual(r["preceding_signature_count"],1)
        signature=r["preceding_signatures"][0]
        self.assertEqual(signature["count"],2)
        self.assertEqual([x["offset"] for x in signature["offsets"]],[0x14,0x10])
        self.assertEqual(signature["last_write_lead_ns"],[10000,10000])
    def test_xbus_cpu_accesses(self):
        events=[Access(0,1,0xf1b2,2,"W",0),Access(100000,1,0xf1b2,2,"W",8),
                Access(100001,1,0xf1b2,2,"W",0),Access(300000,1,0xf1b2,2,"W",8)]
        r=summarize_xbus_ram(["egold-xbus-cpu ns=90000 off=ae width=2 rw=R",
            "egold-xbus-cpu ns=110000 off=b0 width=2 rw=R",
            "egold-xbus-cpu ns=120000 off=b2 width=2 rw=W",
            "egold-xbus-cpu ns=130000 off=400 width=2 rw=R"],events)
        cpu=r["cpu_data_access"]
        self.assertEqual(cpu["rw_counts"],{"R":2,"W":1})
        self.assertEqual(cpu["read_100us_before_pulse"]["total"],1)
        self.assertEqual(cpu["read_100us_after_pulse"]["total"],1)
        self.assertEqual(r["pulse_intervals"]["median_ns"],200000)
        self.assertFalse(cpu["truncated"])
    def test_combined_xbus_and_dominant_ics(self):
        events=[Access(0,1,0xf1b2,2,"W",0),Access(100000,1,0xf1b2,2,"W",8)]
        r=summarize_xbus_ram(["egold-xbus-cpu ns=90000 off=b4 width=2 rw=R",
            "egold-xbus-ram ns=91000 off=b4 width=2",
            "egold-xbus-cpu ns=91010 off=b4 width=2 rw=W"],events)
        cpu=r["cpu_data_access"]
        self.assertTrue(cpu["write_offset_count_match"])
        self.assertEqual([x["rw"] for x in cpu["preceding_signatures"][0]["sequence"]],["R","W"])
        self.assertEqual(cpu["adjacent_read_write_pairs"][0]["delay_ns"],[1010,1010])
        p=summarize_provenance(["egold-c55-cc7 virtual_ns=1 pc=aa code=ff80",
            "egold-io-address pc=101 addr=ff9c rw=R",
            "egold-io-address pc=101 addr=ff9c rw=R",
            "egold-io-address pc=101 addr=ff60 rw=R",
            "egold-c55-cc7 virtual_ns=2 pc=aa code=b102",
            "egold-io-address pc=101 addr=ff9c rw=R"],[])["dominant_ic_sites"]
        self.assertEqual(p["site_count"],3)
        self.assertEqual(p["sites"][0]["phase"],"ff80")
        self.assertEqual(p["sites"][0]["max_consecutive_hardware_markers"],2)
    def test_b102_path_link(self):
        rows=["egold-b102-path ns=100 snapshot=1 pc=dc9e6c entries=2",
              "egold-b102-path-entry snapshot=1 index=0 pc=910000 repeat=3",
              "egold-b102-path-entry snapshot=1 index=1 pc=dc9e60 repeat=1",
              "egold-c55-cc7 virtual_ns=150 pc=dc9e6c code=b102"]
        p=summarize_provenance(rows,[])["b102_path"]
        self.assertEqual(p["linked"][0]["before_cc7_ns"],50)
        self.assertTrue(p["linked"][0]["complete"])
        self.assertEqual(p["linked"][0]["last_blocks"][0]["consecutive_tb_entries"],3)
        p=summarize_provenance(rows[:2]+rows[3:],[])["b102_path"]
        self.assertFalse(p["linked"][0]["complete"])
        self.assertEqual(p["linked"][0]["last_blocks"],[])
    def test_post_store_history(self):
        rows=["egold-c55-cc7 virtual_ns=150 pc=dc9e6c code=b102",
              "egold-b102-path ns=200 snapshot=1 expected_pc=dc9e6c entries=1",
              "egold-b102-path-entry snapshot=1 index=0 pc=dc9e60 repeat=1"]
        p=summarize_provenance(rows,[])["b102_path"]
        self.assertTrue(p["linked"][0]["complete"])
        self.assertEqual(p["linked"][0]["relative_to_cc7_ns"],50)
        rows[0]=rows[0].replace("pc=dc9e6c","pc=dc9e60")
        self.assertEqual(summarize_provenance(rows,[])["b102_path"]["linked"],[])
    def test_observed_block_edge_associations(self):
        rows=["egold-b102-decoder tb=91ef8a pc=91ef90 kind=JMPR",
              "egold-b102-edge tb=91ef8a pc=91ef90 slot=1 target=91ef92",
              "egold-b102-edge tb=91ef8a pc=91ef90 slot=0 target=91f506",
              "egold-b102-decoder tb=91ef92 pc=91ef96 kind=RETS",
              "egold-b102-edge tb=91ef92 pc=91ef96 slot=2 target=0",
              "egold-c55-cc7 virtual_ns=150 pc=dc9e6c code=b102",
              "egold-b102-path ns=200 snapshot=1 expected_pc=dc9e6c entries=3",
              "egold-b102-path-entry snapshot=1 index=0 pc=91ef8a repeat=1",
              "egold-b102-path-entry snapshot=1 index=1 pc=91ef92 repeat=1",
              "egold-b102-path-entry snapshot=1 index=2 pc=dc9e6c repeat=1"]
        p=summarize_provenance(rows,[])["b102_path"]
        edges=p["linked"][0]["edge_associations"]
        self.assertEqual(edges[0]["association"],"unique_direct_match")
        self.assertEqual(edges[0]["candidates"][0]["slot"],1)
        self.assertEqual(edges[0]["candidates"][0]["decoder_kinds"],["JMPR"])
        self.assertEqual(edges[1]["association"],"indirect_candidate")
        self.assertEqual(edges[1]["candidates"][0]["decoder_kinds"],["RETS"])
    def test_runtime_edge_serial_matching(self):
        rows=["egold-b102-decoder tb=91ef8a pc=91ef90 kind=JMPR cc=3 extended=-1",
              "egold-c55-cc7 virtual_ns=150 pc=dc9e6c code=b102",
              "egold-b102-path ns=150 snapshot=1 expected_pc=dc9e6c entries=3 edges=2",
              "egold-b102-path-entry snapshot=1 index=0 pc=91ef8a repeat=2 serial=100",
              "egold-b102-path-entry snapshot=1 index=1 pc=91ef92 repeat=1 serial=101",
              "egold-b102-path-entry snapshot=1 index=2 pc=dc9e6c repeat=1 serial=102",
              "egold-b102-runtime-edge snapshot=1 index=0 serial=100 tb=91ef8a pc=91ef90 slot=1 target=91ef92",
              "egold-b102-runtime-edge snapshot=1 index=1 serial=101 tb=91ef92 pc=91ef96 slot=3 target=dc9e6c"]
        p=summarize_provenance(rows,[])["b102_path"]["linked"][0]
        self.assertTrue(p["runtime_edges_complete"])
        self.assertEqual([e["association"] for e in p["runtime_associations"]],["executed_match","executed_match"])
        self.assertEqual(p["runtime_associations"][0]["condition_selectors"][0]["cc"],3)
        self.assertEqual(p["runtime_associations"][1]["slot"],3)
        rows[-1]=rows[-1].replace("target=dc9e6c","target=dc9e66")
        self.assertEqual(summarize_provenance(rows,[])["b102_path"]["linked"][0]["runtime_associations"][1]["association"],"target_mismatch")
        self.assertFalse(summarize_provenance(rows[:-1],[])["b102_path"]["linked"][0]["runtime_edges_complete"])
    def test_runtime_flag_writer_metadata(self):
        rows=["egold-b102-decoder tb=91ef8a pc=91ef90 kind=JMPR cc=3 extended=-1",
              "egold-b102-flag-writer tb=91ef8a pc=91ef8c kind=ALU_rd op=2 mask=3",
              "egold-b102-flag-writer tb=91ef8a pc=91ef8e kind=MOV_rr op=-1 mask=1",
              "egold-c55-cc7 virtual_ns=150 pc=dc9e6c code=b102",
              "egold-b102-path ns=150 snapshot=1 expected_pc=dc9e6c entries=2 edges=1",
              "egold-b102-path-entry snapshot=1 index=0 pc=91ef8a repeat=1 serial=100",
              "egold-b102-path-entry snapshot=1 index=1 pc=91ef92 repeat=1 serial=101",
              "egold-b102-runtime-edge snapshot=1 index=0 serial=100 tb=91ef8a pc=91ef90 slot=1 target=91ef92 zpc=91ef8e cpc=91ef8c"]
        edge=summarize_provenance(rows,[])["b102_path"]["linked"][0]["runtime_associations"][0]
        self.assertEqual(edge["same_tb_flag_writers"]["Z"],{"pc":"0x91ef8e","categories":[{"kind":"MOV_rr","alu_op":None,"alu_name":None}]})
        self.assertEqual(edge["same_tb_flag_writers"]["C"]["categories"],[{"kind":"ALU_rd","alu_op":2,"alu_name":"SUB"}])
        rows[-1]=rows[-1].replace("cpc=91ef8c","cpc=0")
        edge=summarize_provenance(rows,[])["b102_path"]["linked"][0]["runtime_associations"][0]
        self.assertIsNone(edge["same_tb_flag_writers"]["C"]["pc"])
    def test_compare_source_requires_same_serial_writer(self):
        rows=["egold-b102-flag-writer tb=91efa2 pc=91efb4 kind=ALU_rm op=4 mask=3",
              "egold-c55-cc7 virtual_ns=150 pc=dc9e6c code=b102",
              "egold-b102-path ns=150 snapshot=1 expected_pc=dc9e6c entries=2 edges=1",
              "egold-b102-path-entry snapshot=1 index=0 pc=91efa2 repeat=1 serial=100",
              "egold-b102-path-entry snapshot=1 index=1 pc=91f506 repeat=1 serial=101",
              "egold-b102-runtime-edge snapshot=1 index=0 serial=100 tb=91efa2 pc=91efb8 slot=0 target=91f506 zpc=91efb4 cpc=91efb4 cmp_pc=91efb4 cmp_left=1 cmp_right=2"]
        edge=summarize_provenance(rows,[])["b102_path"]["linked"][0]["runtime_associations"][0]
        self.assertEqual(edge["compare_source"],{"pc":"0x91efb4","left":"general_register","right":"internal_ram_address"})
        rows[-1]=rows[-1].replace("zpc=91efb4 cpc=91efb4","zpc=0 cpc=0")
        edge=summarize_provenance(rows,[])["b102_path"]["linked"][0]["runtime_associations"][0]
        self.assertNotIn("compare_source",edge)
    def test_vector_window_comparison_links_last_actual_path(self):
        rows=["egold-itc41 ns=1000 event=ack enabled=1 pending=1 level=1 group=0 pec=0 result=-1",
              "egold-itc41 ns=500000 event=ack enabled=1 pending=1 level=1 group=0 pec=0 result=-1",
              "egold-c55-cc7 virtual_ns=500100 pc=dc9e6c code=b102",
              "egold-b102-path ns=500100 snapshot=1 expected_pc=dc9e6c entries=3",
              "egold-b102-path-entry snapshot=1 index=0 pc=a4 repeat=1 serial=100",
              "egold-b102-path-entry snapshot=1 index=1 pc=977af6 repeat=1 serial=101",
              "egold-b102-path-entry snapshot=1 index=2 pc=dc9e6c repeat=1 serial=102",
              "egold-vector-summary snapshot=1 total=2 retained=2",
              "egold-vector-window snapshot=1 index=0 ns=1001 serial=10 entries=3 capped=0",
              "egold-vector-entry snapshot=1 window=0 index=0 pc=a4 repeat=1",
              "egold-vector-entry snapshot=1 window=0 index=1 pc=977af6 repeat=2",
              "egold-vector-entry snapshot=1 window=0 index=2 pc=91f55a repeat=1",
              "egold-vector-window snapshot=1 index=1 ns=500001 serial=100 entries=3 capped=0",
              "egold-vector-entry snapshot=1 window=1 index=0 pc=a4 repeat=1",
              "egold-vector-entry snapshot=1 window=1 index=1 pc=977af6 repeat=1",
              "egold-vector-entry snapshot=1 window=1 index=2 pc=dc9e6c repeat=1"]
        v=summarize_provenance(rows,[])["b102_path"]["linked"][0]["vector_prefix_comparison"]
        self.assertTrue(v["final_window_linked"])
        self.assertEqual(v["final_ack_to_marker_ns"],100)
        self.assertEqual(v["comparisons"][0]["common_pc_prefix"],2)
        self.assertEqual(v["comparisons"][0]["repeat_differences"],1)
        self.assertEqual(v["comparisons"][0]["first_divergence"]["final_pc"],"0xdc9e6c")
        rows[-1]=rows[-1].replace("pc=dc9e6c","pc=dc9e66")
        self.assertFalse(summarize_provenance(rows,[])["b102_path"]["linked"][0]["vector_prefix_comparison"]["final_window_linked"])
    def test_vector_selected_edge_exact_serial(self):
        w={"serial":10,"expected_edges":2,"entries":[(0,0xa4,1),(1,0x91ef82,2),
            (2,0x977b2e,1),(3,0x91f55a,1)],
            "edges":[(0,12,0x91ef82,0x91ef88,1,0x977b2e,0x91ef86,0x91ef86),
                     (1,13,0x977b2e,0x977b2e,5,0x91f55a,0,0)]}
        decoders={(0x91ef82,0x91ef88):{"JMPR"},(0x977b2e,0x977b2e):{"RETI"}}
        conditions={(0x91ef82,0x91ef88):{("JMPR",3,-1)}}
        writers={(0x91ef82,0x91ef86):{("ALU_rd",4,3)}}
        complete,rows=vector_edge_associations(w,decoders,conditions,writers)
        self.assertTrue(complete)
        self.assertEqual([r["association"] for r in rows],["executed_match","executed_match"])
        self.assertEqual(rows[1]["decoder_kinds"],["RETI"])
        self.assertEqual(rows[0]["same_tb_flag_writers"]["Z"]["categories"][0]["alu_name"],"CMP")
        w["edges"][0]=(0,11,0x91ef82,0x91ef88,1,0x977b2e,0x91ef86,0x91ef86)
        self.assertEqual(vector_edge_associations(w,decoders,conditions,writers)[1][0]["association"],"missing")
    def test_ic41_context_unique_link_and_equality(self):
        records=[(1000,1500,1,1,1,1,2,2),(500000,500030,0,0,1,0,2,1),
                 (900000,900030,1,1,1,1,1,1)]
        a=summarize_ic41_context(records,[1000,500000,900000],500100,False)
        self.assertEqual(a["completed_before_marker"],2)
        self.assertTrue(a["recent_ack_links"][-1]["unique_link"])
        self.assertFalse(a["recent_ack_links"][-1]["pc_equal"])
        self.assertEqual(a["recent_ack_links"][-1]["return_class"],"0x91f55a")
        self.assertEqual(sum(g["count"] for g in a["equality_groups"]),2)
        a=summarize_ic41_context(records,[1000,500000,500010],500100,True)
        self.assertTrue(a["truncated"])
        self.assertFalse(a["recent_ack_links"][-1]["unique_link"])
        self.assertNotIn("pc_equal",a["recent_ack_links"][-1])
    def test_ic41_context_parser(self):
        rows=["egold-itc41 ns=500000 event=ack enabled=1 pending=1 level=1 group=0 pec=0 result=-1",
              "egold-ic41-context entry_ns=500000 return_ns=500030 pc_equal=1 sp_equal=1 cp_equal=1 psw_equal=1 entry_class=1 return_class=1",
              "egold-c55-cc7 virtual_ns=500100 pc=dc9e6c code=b102",
              "egold-b102-path ns=500100 snapshot=1 expected_pc=dc9e6c entries=1",
              "egold-b102-path-entry snapshot=1 index=0 pc=dc9e6c repeat=1"]
        ctx=summarize_provenance(rows,[])["b102_path"]["linked"][0]["ic41_context"]
        self.assertEqual(ctx["completed_before_marker"],1)
        self.assertTrue(ctx["recent_ack_links"][0]["saved_psw_equal"])
    def test_caller_edges_before_vector(self):
        r={"entries":[(0,0xdc91c0,1),(1,0x86b06c,1),(2,0x91f558,1),(3,0xa4,1),(4,0xdc91c4,1)],
           "entry_serials":{0:100,1:101,2:102,3:103,4:104},
           "expected_edges":3,"edge_records":[(0,100,0xdc91c0,0xdc91c0,0,0x86b06c),
                (1,101,0x86b06c,0x86b06c,0,0x91f558),(2,102,0x91f558,0x91f558,3,0x91f55a)]}
        p=associate_caller_edges(r,{(0xdc91c0,0xdc91c0):{"CALLS"},(0x86b06c,0x86b06c):{"JMPS"}},{},{})
        self.assertTrue(p["complete"])
        self.assertEqual(p["edges"][0]["decoder_kinds"],["CALLS"])
        self.assertEqual(p["edges"][0]["association"],"executed_match")
        self.assertTrue(p["edges"][-1]["asynchronous_vector_boundary"])
        self.assertEqual(p["edges"][-1]["association"],"target_mismatch")
    def test_gpr_provenance_links_selected_cmp_serial(self):
        record={"entries":[(0,0xdc9152,1),(1,0xdc9166,1),(2,0xdc91c4,1)],
                "entry_serials":{0:10,1:20,2:30}}
        src=[(0xdc9168,20,3,2,3,0x86b202,2),(0xdc91d4,30,7,2,3,0x91f558,4)]
        a=summarize_gpr_window(record,(10,7,64,False),src)
        self.assertTrue(a["complete"])
        self.assertEqual(a["sources"][0]["writer_phase"],"first_call")
        self.assertEqual(a["sources"][1]["writer_phase"],"second_call")
        a=summarize_gpr_window(record,(10,7,64,True),src)
        self.assertFalse(a["complete"])
        self.assertIsNone(a["sources"][0]["writer_pc"])
        a=summarize_gpr_window(record,(10,7,64,False),[src[0],(0xdc91d4,31,7,2,3,0x91f558,4)])
        self.assertFalse(a["complete"])
        a=summarize_gpr_window(record,(10,7,64,False),[src[0],(0xdc91d4,30,7,2,1,0,0)])
        self.assertTrue(a["complete"])
        self.assertFalse(a["sources"][1]["single_observed_writer"])
    def test_first_call_input_and_move_source(self):
        record={"entries":[(0,0xdc9152,1),(1,0xdc915e,1),(2,0x86b0be,1),
                 (3,0xdc9166,1),(4,0xdc91c4,1)],
                "entry_serials":{0:10,1:11,2:12,3:20,4:30}}
        src=[(0xdc9168,20,3,2,3,0xdc9166,3),(0xdc91d4,30,7,2,3,0xdc9166,3),
             (0xdc9166,20,3,2,3,0x86b202,2),(0x86b0be,12,2,2,3,0xdc915e,2)]
        a=summarize_gpr_window(record,(10,7,38,False),src,(0xdc915e,11,2,5,0))
        self.assertTrue(a["complete"])
        self.assertEqual(a["sources"][2]["probe_kind"],"move_source")
        self.assertEqual(a["sources"][3]["probe_kind"],"first_call_compare")
        self.assertTrue(a["first_call_input"]["serial_linked"])
        self.assertEqual(a["first_call_input"]["region"],"other_memory")
        self.assertIsNone(a["first_call_input"]["public_mmio_address"])
    def test_input_origin_same_address_writer(self):
        record={"entries":[(0,0xdbbfa8,1),(1,0xdc9152,1),(2,0xdc915e,1),(3,0xdc9166,1),(4,0xdc91c4,1)],
                "entry_serials":{0:8,1:10,2:11,3:20,4:30}}
        src=[(0xdc9168,20,3,2,3,0xdc9166,3),(0xdc91d4,30,7,2,3,0xdc9166,3)]
        a=summarize_gpr_window(record,(10,7,38,False),src,(0xdc915e,11,2,5,0),(2,120,3,1,0xdbbfa8,8))
        self.assertEqual(a["input_origin"]["mapping"],"soc_local_sram")
        self.assertTrue(a["input_origin"]["single_same_address_store"])
        self.assertTrue(a["input_origin"]["writer_tb_in_path"])
        self.assertEqual(a["input_origin"]["writer_tb_distance"],3)
        a=summarize_gpr_window(record,(10,7,38,False),src,(0xdc915e,11,2,5,0),(2,120,1,1,0xdbbfa8,8))
        self.assertFalse(a["input_origin"]["single_same_address_store"])
    def test_writer_instruction_source_link(self):
        record={"entries":[(0,0xdbbfa8,1),(1,0x9219b2,1),(2,0xdc9152,1),(3,0xdc915e,1),
                 (4,0xdc9166,1),(5,0xdc91c4,1)],
                "entry_serials":{0:7,1:8,2:10,3:11,4:20,5:30}}
        src=[(0xdc9168,20,3,2,3,0xdc9166,3),(0xdc91d4,30,7,2,3,0xdc9166,3)]
        origin=(2,120,3,1,0x9219b2,8,0x9219ba,3,1,3,0xdbbfa8,0xdbbfa8,7)
        a=summarize_gpr_window(record,(10,7,38,False),src,(0xdc915e,11,2,5,0),origin)
        w=a["input_origin"]["writer_instruction"]
        self.assertEqual(w["kind"],"MOV_dispr")
        self.assertEqual(w["source_kind"],"gpr_backing")
        self.assertTrue(w["source_writer_tb_in_path"])
        self.assertEqual(w["source_writer_tb_distance"],1)
        origin=origin[:-1]+(9,)
        w=summarize_gpr_window(record,(10,7,38,False),src,(0xdc915e,11,2,5,0),origin)["input_origin"]["writer_instruction"]
        self.assertNotIn("source_writer_tb",w)
    def test_nested_source_instruction(self):
        record={"entries":[(0,0x9219b2,1),(1,0xdc9152,1),(2,0xdc915e,1),(3,0xdc9166,1),(4,0xdc91c4,1)],
                "entry_serials":{0:8,1:10,2:11,3:20,4:30}}
        src=[(0xdc9168,20,3,2,3,0xdc9166,3),(0xdc91d4,30,7,2,3,0xdc9166,3)]
        origin=(2,120,3,1,0x9219b2,8,0x9219fa,2,1,3,0x9219f4,0x9219b2,8,
                 28,0,2,3,2,0,0,0xdbbfa8,7)
        a=summarize_gpr_window(record,(10,7,38,False),src,(0xdc915e,11,2,5,0),origin)
        h=a["input_origin"]["writer_instruction"]["source_instruction"]
        self.assertEqual(h["kind"],"MOV_rdisp")
        self.assertEqual(h["operand_mapping"],"soc_local_sram")
        self.assertEqual(h["operand_writer_tb"],"0xdbbfa8")
        self.assertEqual(h["operand_writer_distance"],1)
    def test_bounded_primary_chain(self):
        record={"entries":[(0,0x9219b2,1),(1,0xdc9152,1),(2,0xdc915e,1),(3,0xdc9166,1),(4,0xdc91c4,1)],
                "entry_serials":{0:8,1:10,2:11,3:20,4:30}}
        src=[(0xdc9168,20,3,2,3,0xdc9166,3),(0xdc91d4,30,7,2,3,0xdc9166,3)]
        origin=(2,120,3,1,0x9219b2,8,0x9219fa,2,1,3,0x9219f4,0x9219b2,8,
                32,7,1,3,0,0,0x9219f2,0x9219b2,8)
        chain=[(0,0x9219f4,8,32,7,1,3,0,0,0x9219f2,0x9219b2,8),
               (1,0x9219f2,8,39,0,1,3,0,0,0x9219ee,0x9219b2,8),
               (2,0x9219ee,8,25,0,2,0,3,0,0,0,0)]
        def result(rows):
            return summarize_gpr_window(record,(10,7,38,False),src,(0xdc915e,11,2,5,0),origin,rows)["input_origin"]["writer_instruction"]["primary_operand_chain"]
        self.assertEqual([r["kind"] for r in result(chain)],["ALU_ri","SHR_i","MOV_rm"])
        self.assertEqual(result(chain)[-1]["operand_mapping"],"xbus_ram")
        wrong=list(chain)
        wrong[1]=(1,0x9219f2,9,*chain[1][3:])
        self.assertEqual(len(result(wrong)),1)
    def test_same_address_memory_parent(self):
        record={"entries":[(0,0x9219b2,1),(1,0xdc9152,1),(2,0xdc915e,1),(3,0xdc9166,1),(4,0xdc91c4,1)],
                "entry_serials":{0:20,1:22,2:23,3:24,4:30}}
        src=[(0xdc9168,24,3,2,3,0xdc9166,3),(0xdc91d4,30,7,2,3,0xdc9166,3)]
        origin=(2,120,3,1,0x9219b2,20,0x9219fa,2,1,3,0x9219f4,0x9219b2,20,
                32,7,1,3,0,0,0x9219f2,0x9219b2,20)
        chain=[(0,0x9219f4,20,32,7,1,3,0,0,0x9219f2,0x9219b2,20),
               (1,0x9219f2,20,26,0,2,3,2,0,0xdbbfae,0xdbbfae,9)]
        parent=(1,0xdbbfae,9,6,0,2,0,3,0,0,0,0)
        def row(parents,early=None,early_assoc=None):
            return summarize_gpr_window(record,(22,7,38,False),src,(0xdc915e,23,2,5,0),origin,chain,parents,early,early_assoc)["input_origin"]["writer_instruction"]["primary_operand_chain"][1]
        self.assertEqual(row([parent])["memory_parent"]["kind"],"MOV_posti")
        self.assertEqual(row([parent])["memory_parent"]["source_mapping"],"xbus_ram")
        self.assertNotIn("memory_parent",row([parent,parent]))
        self.assertNotIn("memory_parent",row([(1,0xdbbfae,10,*parent[3:])]))
        # A copy from a second SRAM writer and its register producer.
        first=(1,0xdbbfae,9,7,0,2,3,2,0,0x92110e,0x92110c,3)
        second=(1,0x92110e,3,2,0,1,3,0,0,0x92110c,0x92110c,3)
        last=(1,0x92110c,3,25,0,2,0,7,0xe806,0,0,0)
        node=row([first,second,last])["memory_parent"]["memory_parent"]
        self.assertEqual(node["kind"],"MOV_indr")
        self.assertEqual(node["register_parent"]["public_mmio_address"],"0xe806")
        backwards=(1,0x92110e,4,*second[3:])
        self.assertNotIn("memory_parent",row([first,backwards,last])["memory_parent"])
        # Nearby TB in the selected code region; classify only whitelisted SFR.
        last_load=(1,0x92110c,3,25,0,2,3,2,0,0x9210f2,0x9210f0,2)
        old_store=(1,0x9210f2,2,1,0,3,0,0,0xff9a,0,0,0)
        older=row([first,second,last_load,old_store])["memory_parent"]["memory_parent"]["register_parent"]["memory_parent"]
        self.assertEqual(older["tb"],"0x9210f0")
        self.assertEqual(older["source_kind"],"short_sfr")
        self.assertEqual(older["public_mmio_address"],"0xff9a")
        # A linked write is not proof of unchanged data. Expose only a
        # comparison outcome, never the values or backing addresses.
        old_gpr=(1,0x9210f2,2,4,0,1,3,0,0,0x923372,0x923334,1,2)
        old_reg=(1,0x923372,1,23,0,0,0,0,0,0,0,0,0)
        older2=row([first+(1,),second+(1,),last_load+(1,),old_gpr,old_reg])["memory_parent"]["memory_parent"]["register_parent"]["memory_parent"]
        self.assertFalse(older2["source_matches_observed_store"])
        self.assertEqual(older2["register_parent"]["source_kind"],"immediate")
        self.assertNotIn("source_matches_observed_store",older2["register_parent"])
        # Classification is separate from attribution: a multi-write
        # category can be known without assigning the data source to it.
        unclassified_source=(1,0x923372,1,53,0,0,0,0,0,0,0,0,0)
        leaf=row([first,second,last_load,old_gpr,unclassified_source])["memory_parent"]["memory_parent"]["register_parent"]["memory_parent"]["register_parent"]
        self.assertEqual(leaf["kind"],"CMPX_i")
        self.assertEqual(leaf["source_kind"],"unknown")
        self.assertNotIn("source_writer_pc",leaf)
        # A full canonical local-SRAM history extends beyond the 16K ring.
        bit=(1,0x923372,1,18,0,1,3,0,0,0x92336e,0x923334,1,1)
        old_load=(1,0x92336e,1,28,0,2,0,2,0,0,0,0,0,1,123456)
        old_gpr_later=(1,0x9210f2,2,4,0,1,3,0,0,0x923372,0x923334,1,1)
        history=row([first,second,last_load,old_gpr_later,bit,old_load])["memory_parent"]["memory_parent"]["register_parent"]["memory_parent"]["register_parent"]["register_parent"]
        self.assertEqual(history["source_sram_history"],"no_ordinary_store_observed")
        self.assertEqual(history["sram_history_store_count"],123456)
        self.assertNotIn("source_writer_pc",history)
        early_first=(1,0xdbbfae,9,7,0,2,3,2,0,0x92110e,0x92110c,5)
        early_second=(1,0x92110e,5,2,0,1,3,0,0,0x92110c,0x92110c,5)
        early_load=(1,0x92110c,5,25,0,2,3,2,0,0x9210f2,0x9210f0,4)
        early_store=(1,0x9210f2,4,4,0,1,3,0,0,0x923372,0x923334,3,1)
        early_bit=(1,0x923372,3,18,0,1,3,0,0,0x92336e,0x923334,3,1)
        historic_load=(1,0x92336e,3,28,0,2,3,2,0,0x92304e,0x923008,1,1,2,123456)
        historic_store=(1,0x92304e,1,1,0,3,0,0,0xff9a,0,0,0)
        old=row([early_first,early_second,early_load,early_store,early_bit,historic_load,historic_store])["memory_parent"]["memory_parent"]["register_parent"]["memory_parent"]["register_parent"]["register_parent"]["memory_parent"]
        self.assertEqual(old["pc"],"0x92304e")
        self.assertEqual(old["source_kind"],"short_sfr")
        saved=(1,0xdbbfae,9,2,0,1,3,0,0,0x86b2be,0x86b2be,2)
        immediate=(1,0x86b2be,2,23,0,0,0,0,0,0,0,0)
        root={2:[(0,0x86b2a0,1,1),(1,0x86b2be,1,2)]}
        leaf=row([saved,immediate],root)["memory_parent"]["register_parent"]
        self.assertEqual(leaf["kind"],"MOV_rd")
        self.assertTrue(leaf["earlier_path"]["serial_linked"])
        assoc={2:{"runtime_edges_complete":True,"selected_edges":[{"from_tb":"0x86b2a0","next_tb":"0x86b2be","association":"executed_match"}], "decision_operand_comparison":{"pc":"0xdc9e62","equal":False}}}
        leaf_with_edges=row([saved,immediate],root,assoc)["memory_parent"]["register_parent"]
        self.assertEqual(leaf_with_edges["earlier_path"]["selected_edges"][0]["next_tb"],"0x86b2be")
        self.assertFalse(leaf_with_edges["earlier_path"]["decision_operand_comparison"]["equal"])

        self.assertNotIn("earlier_path",row([saved,immediate],{2:[(0,0x86b2a0,1,1)]})["memory_parent"]["register_parent"])







    def test_pcf8812_timed_blocks(self):
        report=summarize_pcf8812(["egold-pcf8812-reset",
            "egold-pcf8812-aggregate bytes=3 virtual_ns=100",
            "egold-pcf8812-aggregate bytes=7 virtual_ns=120",
            "egold-pcf8812-reset",
            "egold-pcf8812-aggregate bytes=2 virtual_ns=200",
            "egold-pcf8812-aggregate bytes=2 virtual_ns=210",
            "egold-pcf8812-aggregate bytes=5"])
        self.assertEqual(report["accepted_bytes_observed"],12)
        self.assertEqual(report["ddram_timeline"],[
            {"virtual_ns":100,"epoch":1,"bytes":3,"delta":3},
            {"virtual_ns":120,"epoch":1,"bytes":7,"delta":4},
            {"virtual_ns":200,"epoch":2,"bytes":2,"delta":2}])

    def test_pcf8812_aggregate_reset(self):
        report=summarize_pcf8812(["egold-pcf8812-reset","egold-pcf8812-aggregate bytes=3",
                                  "egold-pcf8812-aggregate bytes=7","egold-pcf8812-reset",
                                  "egold-pcf8812-aggregate bytes=2","egold-pcf8812-aggregate bytes=2",
                                  "egold-pcf8812-aggregate bytes=1","egold-pcf8812-reset"])
        self.assertEqual(report["accepted_bytes_observed"],10)
        self.assertEqual(report["max_bytes_per_observed_epoch"],7)
        self.assertEqual(report["final_epoch_bytes"],0)
        self.assertEqual(report["reset_events"],3)
        self.assertEqual(report["implicit_counter_resets"],1)
        self.assertTrue(report["trace_observed"])
        self.assertFalse(summarize_pcf8812([])["trace_observed"])
        self.assertEqual(summarize_pcf8812(["egold-pcf8812-reset"])["accepted_bytes_observed"],0)
        routing=summarize_pcf8812(["egold-pcf8812-select selected=1","egold-pcf8812-cd command=1",
            "egold-pcf8812-route selected=1 command=1 reset=0 framed=0 words=1",
            "egold-pcf8812-route selected=1 command=0 reset=0 framed=2 words=3",
            "egold-pcf8812-route selected=0 command=0 reset=0 framed=1 words=2",
            "egold-pcf8812-route selected=1 command=0 reset=1 framed=1 words=1"])["routing"]
        self.assertEqual(routing["selected_command_words"],1)
        self.assertEqual(routing["selected_data_words"],4)
        self.assertEqual(routing["deselected_words"],2)
        self.assertEqual(routing["selected_reset_words"],1)
        self.assertEqual(routing["selected_framed_words"],1)
        dispatch=summarize_pcf8812(["egold-ssc-dispatch route=0 bits=8",
            "egold-ssc-dispatch route=0 bits=8","egold-ssc-dispatch route=1 bits=16",
            "egold-ssc-dispatch route=2 bits=12"])["ssc_dispatch"]
        self.assertEqual(dispatch["completed"],4)
        half=summarize_pcf8812(["egold-ssc-config old_en=0 en=1 master=1 lb=1 bits=8 virtual_ns=100",
            "egold-ssc-dispatch route=3 bits=8"])["ssc_dispatch"]
        self.assertEqual(half["completed"],1)
        self.assertEqual(half["categories"],[{"route":"loopback_with_external_tx","bits":8,"count":1}])
        self.assertEqual(half["config_counts"][0]["lb"],1)
        self.assertEqual(half["config_examples"][0]["virtual_ns"],100)
        gpio=summarize_pcf8812(["egold-gpio-state virtual_ns=10 port=7 bit=3 func=0 dir=1 level=0",
           "egold-ssc-dispatch route=3 bits=8 virtual_ns=50",
           "egold-gpio-state virtual_ns=100 port=7 bit=3 func=0 dir=1 level=1",
           "egold-ssc-dispatch route=3 bits=16 virtual_ns=150",
           "egold-gpio-state virtual_ns=200 port=7 bit=3 func=1 dir=1 level=0",
           "egold-ssc-dispatch route=3 bits=8 virtual_ns=220",
           "egold-ssc-dispatch route=0 bits=8 virtual_ns=300"])["gpio_context"]
        self.assertEqual(gpio["timed_bus_dispatches"],3)
        self.assertEqual(gpio["toggling_driven_pins"],1)
        row=next(r for r in gpio["pins"] if r["pin"]=="P7.3")
        self.assertEqual((row["low_transfers"],row["high_transfers"],row["not_gpio_output_or_unobserved_transfers"]),(1,1,1))
        self.assertEqual(row["transfers_with_state_change_within_100us"],1)


        self.assertEqual(dispatch["categories"],[
            {"route":"loopback","bits":8,"count":2},{"route":"external_bus","bits":16,"count":1},
            {"route":"unsupported","bits":12,"count":1}])


    def test_empty(self):
        self.assertEqual(summary([])["events"],0)
        self.assertEqual(compare([],[])["equal_prefix"],0)
    def test_truncation(self):
        _,loss=parse(["egold-mmio truncated"])
        self.assertEqual(loss,1)
if __name__=="__main__":
    unittest.main()
