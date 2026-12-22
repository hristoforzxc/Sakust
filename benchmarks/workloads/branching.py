LIMIT = 50_000_000


def main() -> None:
    index = 0
    total = 0
    while index < LIMIT:
        if index % 2 == 0:
            total += index
        else:
            total -= index
        index += 1
    print(total)


if __name__ == "__main__":
    main()
