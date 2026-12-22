package main

import (
	"bufio"
	"bytes"
	"fmt"
	"os"
	"strings"
	"unicode/utf8"
)

func main() {
	data, err := os.ReadFile(os.Args[1])
	if err != nil || !utf8.Valid(data) || bytes.IndexByte(data, 0) >= 0 {
		os.Exit(1)
	}
	text := string(data)
	counts := make(map[string]int64)
	var keys []string
	for len(text) > 0 {
		i := strings.IndexAny(text, " \t\r\n\v\f")
		if i < 0 {
			i = len(text)
		}
		if i > 0 {
			word := text[:i]
			counts[word]++
			if counts[word] == 1 {
				keys = append(keys, word)
			}
		}
		if i == len(text) {
			break
		}
		text = text[i+1:]
	}
	out := bufio.NewWriter(os.Stdout)
	for _, word := range keys {
		fmt.Fprintf(out, "%s\t%d\n", word, counts[word])
	}
	if out.Flush() != nil {
		os.Exit(1)
	}
}
