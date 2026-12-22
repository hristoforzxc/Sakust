using System;
using System.Collections.Generic;
using System.IO;
using System.Text;

class Count {
    static int Main(string[] args) {
        var utf8 = new UTF8Encoding(false, true);
        var text = utf8.GetString(File.ReadAllBytes(args[0]));
        if (text.IndexOf('\0') != -1) return 1;
        var counts = new Dictionary<string, long>(StringComparer.Ordinal);
        var keys = new List<string>();
        var separators = new[] { ' ', '\t', '\r', '\n', '\v', '\f' };
        foreach (var word in text.Split(separators, StringSplitOptions.RemoveEmptyEntries)) {
            long previous;
            if (!counts.TryGetValue(word, out previous)) keys.Add(word);
            counts[word] = previous + 1;
        }
        using (var output = new StreamWriter(Console.OpenStandardOutput(), utf8)) {
            foreach (var word in keys) {
                output.Write(word);
                output.Write('\t');
                output.Write(counts[word]);
                output.Write('\n');
            }
        }
        return 0;
    }
}
