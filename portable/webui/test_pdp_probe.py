from unittest import mock as m
import server

def probe(reg=True,existing=False,active=False,fail=False,obex=False):
    def answer(cmd,timeout=6):
        replies={
            "AT+CGREG?":"+CGREG: 0,"+("1" if reg else "2"),
            "AT+CGATT?":"+CGATT: 1",
            "AT+CGDCONT?":'+CGDCONT: 1,"IP","old"' if existing else "",
            "AT+CGACT?":"+CGACT: 2,1" if active else "",
            'AT+CGDCONT=1,"IP","internet"':"",
            "AT+CGACT=1,1":"",
            "AT+CGPADDR=1":"+CGPADDR: 1,10.0.2.15",
            "AT+CGACT=0,1":"",
            "AT+CGDCONT=1":"",
        }
        if fail and cmd=="AT+CGACT=1,1": raise RuntimeError("No response")
        return replies[cmd]+"\r\nOK\r\n"
    server.PHONE_OBEX.mode="disconnected"
    server.PHONE_OBEX.connected=obex
    with m.patch.object(server.EMULATOR,"_alive",return_value=True), \
         m.patch.object(type(server.SERIAL_BRIDGE),"connected",new_callable=m.PropertyMock,return_value=True), \
         m.patch.object(server.PHONE_OBEX,"_at",side_effect=answer) as at:
        if obex:
            try:server.gprs_pdp_test();raise AssertionError("OBEX not protected")
            except RuntimeError:pass
            assert not at.called
            return {},[]
        out=server.gprs_pdp_test()
        calls=[e.args[0] for e in at.call_args_list]
        return out,calls
r,c=probe()
assert "+CGPADDR: 1,10.0.2.15" in r["AT+CGPADDR=1 [test]"]
assert c[-2:]==["AT+CGACT=0,1","AT+CGDCONT=1"],c
for kwargs in [{"existing":True},{"active":True},{"reg":False}]:
    r,c=probe(**kwargs)
    assert "PDP TEST" in r and not any(i in c for i in ["AT+CGACT=1,1",'AT+CGDCONT=1,"IP","internet"',"AT+CGDCONT=1"])
r,c=probe(fail=True)
assert any("ERROR" in x for x in r["AT+CGACT=1,1"])
assert c[-2:]==["AT+CGACT=0,1","AT+CGDCONT=1"],c
probe(obex=True)
print("PDP probe regression: temporary context, IP, cleanup, timeout cleanup, existing/active context, no registered network, OBEX guard: PASS (mock modem)")
