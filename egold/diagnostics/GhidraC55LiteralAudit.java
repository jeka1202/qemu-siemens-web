// SPDX-License-Identifier: MIT
// Read-only public C55 FW24 analysis: report aggregate references only.
// No guest bytes, addresses, disassembly, identity or security data exported.
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.data.ArrayDataType;
import ghidra.program.model.data.CharDataType;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.symbol.Reference;
import ghidra.program.model.symbol.ReferenceIterator;
import java.nio.charset.StandardCharsets;
import java.util.*;

public class GhidraC55LiteralAudit extends GhidraScript {
    private static final byte[] LITERAL = "Wrong Software".getBytes(StandardCharsets.US_ASCII);
    private static final long BASE = 0x800000L;
    private static final int SIZE = 8 * 1024 * 1024;

    private byte[] original() throws Exception {
        byte[] bytes = new byte[SIZE];
        int n = currentProgram.getMemory().getBytes(toAddr(BASE), bytes);
        if (n != SIZE) throw new IllegalStateException("geometry_mismatch");
        return bytes;
    }
    private List<Integer> occurrences(byte[] bytes) {
        List<Integer> out = new ArrayList<>();
        for (int i=0; i+LITERAL.length<=bytes.length; ++i) {
            boolean match=true;
            for (int j=0;j<LITERAL.length;j++) if(bytes[i+j]!=LITERAL[j]) {match=false;break;}
            if(match) out.add(i);
        }
        return out;
    }
    private long countAligned(byte[] bytes, long pattern) {
        long count=0;
        for (int i=0;i+4<=bytes.length;i+=2) {
            long v=(bytes[i]&255L)|((bytes[i+1]&255L)<<8)|
                ((bytes[i+2]&255L)<<16)|((bytes[i+3]&255L)<<24);
            if(v==pattern)count++;
        }
        return count;
    }
    @Override protected void run() throws Exception {
        byte[] bytes=original();
        List<Integer> hits=occurrences(bytes);
        String mode=getScriptArgs()[0];
        if ("seed".equals(mode)) {
            for(MemoryBlock b:currentProgram.getMemory().getBlocks()) {
                if(b.getStart().getOffset()==BASE && b.getSize()==SIZE) {
                    b.setWrite(false); b.setRead(true); b.setExecute(true);
                }
            }
            int seeded=0;
            for (int off:hits) {
                try {
                    if(createData(toAddr(BASE+off),new ArrayDataType(CharDataType.dataType,LITERAL.length,1))!=null)
                        seeded++;
                } catch(Exception ignored) { }
            }
            boolean entry=disassemble(toAddr(BASE));
            println("EGOLD_STATIC_SEED literal_matches="+hits.size()+" literal_data_seeded="+seeded+" entry_decoded="+entry);
            return;
        }
        Set<Function> directFunctions=new HashSet<>(),nearFunctions=new HashSet<>();
        long directCode=0,directData=0,nearCode=0,linearPointers=0,farPointers=0;
        Listing listing=currentProgram.getListing();
        FunctionManager functions=currentProgram.getFunctionManager();
        for(int off:hits) {
            long address=BASE+off;
            linearPointers+=countAligned(bytes,address);
            long page=address>>>14,offset=address&0x3fff;
            farPointers+=countAligned(bytes,(page<<16)|offset);
            for(int d=-8;d<=8;d+=2) {
                Address target=toAddr(address+d);
                ReferenceIterator it=currentProgram.getReferenceManager().getReferencesTo(target);
                while(it.hasNext()) {
                    Reference r=it.next();
                    Address from=r.getFromAddress();
                    Instruction ins=listing.getInstructionContaining(from);
                    if(d==0) {
                        if(ins!=null) {
                            directCode++;
                            Function f=functions.getFunctionContaining(from);
                            if(f!=null)directFunctions.add(f);
                        } else directData++;
                    } else if(ins!=null) {
                        nearCode++;
                        Function f=functions.getFunctionContaining(from);
                        if(f!=null)nearFunctions.add(f);
                    }
                }
            }
        }
        Set<Function> callers=new HashSet<>();
        for(Function f:directFunctions) {
            ReferenceIterator it=currentProgram.getReferenceManager().getReferencesTo(f.getEntryPoint());
            while(it.hasNext()) {
                Reference r=it.next();
                if(!r.getReferenceType().isCall())continue;
                Function caller=functions.getFunctionContaining(r.getFromAddress());
                if(caller!=null)callers.add(caller);
            }
        }
        long instructions=0;
        InstructionIterator ins=listing.getInstructions(true);
        while(ins.hasNext()){ins.next();instructions++;}
        println("EGOLD_STATIC_SUMMARY literal_matches="+hits.size()+" decoded_instructions="+instructions+
            " decoded_functions="+functions.getFunctionCount()+" direct_code_refs="+directCode+
            " direct_data_refs="+directData+" direct_functions="+directFunctions.size()+
            " neighboring_code_refs="+nearCode+" neighboring_functions="+nearFunctions.size()+
            " direct_ref_callers="+callers.size()+" aligned_linear_pointer_candidates="+linearPointers+
            " aligned_far_pointer_candidates="+farPointers);
    }
}
