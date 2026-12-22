import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.LinkedHashMap;
import java.util.StringTokenizer;

public class Count {
    public static void main(String[] args) throws IOException {
        var text = Files.readString(Path.of(args[0]), StandardCharsets.UTF_8);
        if (text.indexOf(0) >= 0) System.exit(1);
        var tokens = new StringTokenizer(text, " \t\r\n\013\f");
        var counts = new LinkedHashMap<String, Long>();
        while (tokens.hasMoreTokens()) counts.merge(tokens.nextToken(), 1L, Long::sum);
        var out = new BufferedWriter(new OutputStreamWriter(System.out, StandardCharsets.UTF_8));
        for (var item : counts.entrySet()) {
            out.write(item.getKey());
            out.write('\t');
            out.write(item.getValue().toString());
            out.write('\n');
        }
        out.flush();
    }
}
