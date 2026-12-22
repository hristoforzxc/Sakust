text = "Sakust café".encode("utf-8")
total = 0

for _ in range(500_000):
    for index in range(len(text)):
        total += text[index]

print(total)
