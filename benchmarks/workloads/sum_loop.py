LIMIT = 100_000_000


def main() -> None:
    index = 0
    total = 0
    while index < LIMIT:
        total += index
        index += 1
    print(total)


if __name__ == "__main__":
    main()
