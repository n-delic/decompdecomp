// decompdecomp: list every function Ghidra's analysis found in the imported program, one JSON object per line:
// {"entry": 4198400, "end": 4198420, "name": "FUN_00401000", "source": "DEFAULT", "purge": 8,
//  "convention": "__stdcall", "params": 2, "thunk": false}
// end is one past the highest address of the function's body. A function Ghidra's Function ID matched in its
// databases of Visual C++'s libraries has three more fields, from its "Function ID Analyzer" bookmark and its plate
// comment: {"library_match": "single", "library": "?Get@CFoo@@QAEHXZ", "library_from": "Visual Studio 2003 Release"}.
// library_match is "single" (one name), "same" (several, of one name) or "different" (several names: Ghidra's
// FID_conflict), and library the decorated name the bookmark gives, for the first two only. Run by analyzeHeadless
// as a post-script; the output path is its argument.
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.Bookmark;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionIterator;

import java.io.FileOutputStream;
import java.io.OutputStreamWriter;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;

public class DecompWtfFunctions extends GhidraScript {
    private static String quote(String s) {
        StringBuilder b = new StringBuilder("\"");
        for (char c : s.toCharArray()) {
            if (c == '"' || c == '\\') b.append('\\').append(c);
            else if (c < 0x20) b.append(String.format("\\u%04x", (int) c));
            else b.append(c);
        }
        return b.append('"').toString();
    }

    // What Function ID says about a function: its bookmark's kind and name, and its plate comment's libraries, as the
    // fields after "thunk" (ApplyFidEntriesCommand: "Library Function - Single Match, <name>", "... Multiple
    // Matches, Same <name>" or "... Different <name>", and a "Library: " or "Libraries: " line); "" when none matched.
    private String library(Function f) {
        String kind = "", name = "", from = "";
        for (Bookmark b : currentProgram.getBookmarkManager().getBookmarks(f.getEntryPoint())) {
            if (!b.getCategory().equals("Function ID Analyzer") || b.getComment() == null) continue;
            String text = b.getComment().trim();
            kind = text.contains("Single Match") ? "single" : text.contains("Matches, Same") ? "same" : "different";
            String[] words = text.split("\\s+");
            name = kind.equals("different") ? "" : words[words.length - 1];
        }
        if (kind.isEmpty()) return "";
        String comment = f.getComment();
        for (String line : comment == null ? new String[0] : comment.split("\n")) {
            if (line.startsWith("Library: ") || line.startsWith("Libraries: ")) {
                from = line.substring(line.indexOf(": ") + 2).trim();
            }
        }
        return ", \"library_match\": " + quote(kind) + ", \"library\": " + quote(name) + ", \"library_from\": " + quote(from);
    }

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        try (PrintWriter w = new PrintWriter(new OutputStreamWriter(new FileOutputStream(args[0]), StandardCharsets.UTF_8))) {
            FunctionIterator it = currentProgram.getFunctionManager().getFunctions(true);
            while (it.hasNext() && !monitor.isCancelled()) {
                Function f = it.next();
                if (f.isExternal()) continue;
                long entry = f.getEntryPoint().getOffset();
                long end = f.getBody().getMaxAddress().getOffset() + 1;
                StringBuilder ranges = new StringBuilder();
                for (ghidra.program.model.address.AddressRange range : f.getBody().getAddressRanges()) {
                    if (ranges.length() > 0) ranges.append(',');
                    ranges.append('[').append(range.getMinAddress().getOffset()).append(',')
                        .append(range.getMaxAddress().getOffset() + 1).append(']');
                }
                w.println("{\"entry\": " + entry + ", \"end\": " + end + ", \"name\": " + quote(f.getName())
                        + ", \"ranges\": [" + ranges + "]"
                        + ", \"source\": " + quote(f.getSymbol().getSource().toString())
                        + ", \"purge\": " + f.getStackPurgeSize()
                        + ", \"convention\": " + quote(String.valueOf(f.getCallingConventionName()))
                        + ", \"params\": " + f.getParameterCount()
                        + ", \"thunk\": " + f.isThunk() + library(f) + "}");
            }
        }
    }
}
