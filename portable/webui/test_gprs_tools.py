import tempfile,threading,urllib.request,unittest.mock as m
from pathlib import Path
import server

def mock_answers(registration, attachment):
    states={"registered":registration, "attached":attachment}
    def answer(cmd,timeout=8):
        if cmd=="AT":return "\r\nOK\r\n"
        if cmd=="AT+COPS=0":
            states["registered"]=True
            return "\r\nOK\r\n"
        if cmd=="AT+CGATT=1":
            states["attached"]=True
            return "\r\nOK\r\n"
        responses={
            "AT+CREG?":"+CREG: 0,"+("1" if states["registered"] else "2"),
            "AT+COPS?":'+COPS: 0,2,"00101"',
            "AT+CGREG?":"+CGREG: 0,"+("1" if states["attached"] else "0"),
            "AT+CGATT?":"+CGATT: "+("1" if states["attached"] else "0"),
            "AT+CGDCONT?":'+CGDCONT: 1,"IP","internet"',
            "AT+CGACT?":"+CGACT: 1,0",
            "AT+CGPADDR=1":"+CGPADDR: 1,0.0.0.0",
        }
        return "\r\n"+responses[cmd]+"\r\nOK\r\n"
    return answer

with m.patch.object(server.EMULATOR,"_alive",return_value=True), m.patch.object(type(server.SERIAL_BRIDGE),"connected",new_callable=m.PropertyMock,return_value=True), m.patch.object(server.time,"sleep"):
    server.PHONE_OBEX.mode="disconnected"
    server.PHONE_OBEX.connected=False
    with m.patch.object(server.PHONE_OBEX,"_at",side_effect=mock_answers(False,False)) as at:
        result=server.gprs_diagnostics(False)
        assert "+CREG: 0,2" in result["AT+CREG?"]
        assert "+CGACT: 1,0" in result["AT+CGACT?"]
        assert not any(x.args[0] in {"AT+COPS=0","AT+CGATT=1"} for x in at.call_args_list)
        result=server.gprs_diagnostics(True)
        order=[x.args[0] for x in at.call_args_list]
        assert order.index("AT+COPS=0")<order.index("AT+CGATT=1")
        assert "+CREG: 0,1" in result["AT+CREG?"]
        assert "+CGATT: 1" in result["AT+CGATT?"]
        assert "0.0.0.0" in result["AT+CGPADDR=1"][0]
        assert "AT+COPS?" in result and "AT+CGDCONT?" in result
        before=at.call_count
        server.PHONE_OBEX.connected=True
        try:server.gprs_diagnostics(True);raise AssertionError("OBEX guard missing")
        except RuntimeError:pass
        assert before==at.call_count
        server.PHONE_OBEX.connected=False
    with m.patch.object(server.PHONE_OBEX,"_at",side_effect=mock_answers(True,True)) as at:
        result=server.gprs_diagnostics(True)
        assert not any(x.args[0] in {"AT+COPS=0","AT+CGATT=1"} for x in at.call_args_list)
    answer=mock_answers(False,False)
    def no_network(cmd,timeout=8):
        if cmd=="AT+COPS=0":return "\r\nOK\r\n"
        return answer(cmd,timeout)
    with m.patch.object(server.PHONE_OBEX,"_at",side_effect=no_network) as at:
        result=server.gprs_diagnostics(True)
        assert "AUTO" in result
        assert not any(x.args[0]=="AT+CGATT=1" for x in at.call_args_list)
print("GPRS: read-only status, auto network search/attach, PDP status, already attached, failed search and OBEX guard: PASS (mock modem)")

with tempfile.TemporaryDirectory() as td:
 with m.patch.object(server,"RUNTIME",Path(td)):
  http=server.ThreadingHTTPServer(("127.0.0.1",0),server.Handler)
  t=threading.Thread(target=http.serve_forever,daemon=True);t.start()
  try:
   req=urllib.request.Request(f"http://127.0.0.1:{http.server_port}/gprs-test",headers={"User-Agent":"Offline fixture test"})
   with urllib.request.urlopen(req,timeout=5) as f:assert b"GPRS OK" in f.read()
   assert "Offline fixture test" in (Path(td)/"gprs-test.log").read_text()
  finally:http.shutdown();http.server_close()
print("Local HTTP GPRS test response and log: PASS (not guest traffic)")

