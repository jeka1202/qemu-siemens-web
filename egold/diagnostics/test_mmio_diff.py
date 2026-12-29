import unittest
from mmio_diff import Access, parse, summary, compare

def line(ns,pc,addr,width,rw,value):
    return f"egold-mmio ns={ns} pc={pc:x} addr={addr:x} width={width} rw={rw} value={value:x}"

class TestDiff(unittest.TestCase):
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
    def test_empty(self):
        self.assertEqual(summary([])["events"],0)
        self.assertEqual(compare([],[])["equal_prefix"],0)
    def test_truncation(self):
        _,loss=parse(["egold-mmio truncated"])
        self.assertEqual(loss,1)
if __name__=="__main__":
    unittest.main()
