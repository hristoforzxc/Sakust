LIMIT = 50_000_000


def increment(value: int) -> int:
    return value + 1


def main() -> None:
    index = 0
    total = 0
    while index < LIMIT:
        total = increment(total)
        index += 1
    print(total)


if __name__ == "__main__":
    main()
