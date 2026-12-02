//@category Analysis
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import java.nio.file.*;
import java.util.*;
public class Gr240Exact extends GhidraScript {
 public void run() throws Exception {
  var out=new StringBuilder("Static pseudocode and instruction listing. Inferred base 0x1c000.\n");
  var dc=new DecompInterface();dc.openProgram(currentProgram);
  for(String s:Arrays.copyOfRange(getScriptArgs(),1,getScriptArgs().length)){
   var a=toAddr(s);var f=getFunctionContaining(a);out.append("\nTARGET "+a+"\n");
   for(var r:getReferencesTo(a))out.append("REF "+r+"\n");
   if(f==null){out.append("NO FUNCTION\n");continue;}
   out.append("FUNCTION "+f.getEntryPoint()+"\n");var res=dc.decompileFunction(f,30,monitor);
   if(res.getDecompiledFunction()!=null)out.append(res.getDecompiledFunction().getC());
   var it=currentProgram.getListing().getInstructions(f.getBody(),true);
   while(it.hasNext()){var i=it.next();out.append(i.getAddress()+" "+HexFormat.of().formatHex(i.getBytes())+" "+i+"\n");}
  }
  dc.dispose();Files.writeString(Path.of(getScriptArgs()[0]),out.toString());
 }
}
