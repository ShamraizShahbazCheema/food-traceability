"""A small QR code generator (byte mode, versions 1 to 5, error level L).

Written here so the project needs no extra library. It holds up to 106 bytes,
which is enough for a trace link.
"""
DATA = {1: 19, 2: 34, 3: 55, 4: 80, 5: 108}  # data codewords per version
ECC = {1: 7, 2: 10, 3: 15, 4: 20, 5: 26}     # error correction codewords


def _gf_multiply(a, b):
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = (a << 1) ^ (0x11D if a & 0x80 else 0)
        b >>= 1
    return result


def _error_correction(data, degree):
    generator, root = [1], 1
    for _ in range(degree):
        generator = [a ^ _gf_multiply(b, root)
                     for a, b in zip(generator + [0], [0] + generator)]
        root = _gf_multiply(root, 2)
    remainder = list(data) + [0] * degree
    for i in range(len(data)):
        factor = remainder[i]
        for j, g in enumerate(generator):
            remainder[i + j] ^= _gf_multiply(g, factor)
    return remainder[len(data):]


def matrix(message):
    """Return the QR code as rows of booleans (True means a dark square)."""
    raw = message.encode("utf-8")
    version = next((v for v in DATA if len(raw) + 2 <= DATA[v]), None)
    if version is None:
        raise ValueError("The text is too long for this QR generator.")

    # Mode (0100), length, data, terminator, then padding
    bits = f"0100{len(raw):08b}" + "".join(f"{b:08b}" for b in raw) + "0000"
    data = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    data += [(0xEC, 0x11)[i % 2] for i in range(DATA[version] - len(data))]
    stream = "".join(f"{b:08b}" for b in data + _error_correction(data, ECC[version]))

    size = 17 + 4 * version
    grid = [[None] * size for _ in range(size)]

    # Three finder patterns with their white borders
    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= top + r < size and 0 <= left + c < size:
                    ring = max(abs(r - 3), abs(c - 3))
                    grid[top + r][left + c] = ring in (0, 1, 3)
    if version > 1:  # alignment pattern
        middle = size - 7
        for r in range(-2, 3):
            for c in range(-2, 3):
                grid[middle + r][middle + c] = max(abs(r), abs(c)) != 1
    for i in range(8, size - 8):  # timing patterns
        grid[6][i] = grid[i][6] = i % 2 == 0

    # Format information for error level L and mask 0, stored twice
    fmt = 0b111011111000100
    bit = [bool(fmt >> i & 1) for i in range(15)]
    first = [(0, 8), (1, 8), (2, 8), (3, 8), (4, 8), (5, 8), (7, 8), (8, 8),
             (8, 7), (8, 5), (8, 4), (8, 3), (8, 2), (8, 1), (8, 0)]
    second = ([(8, size - 1 - i) for i in range(8)]
              + [(size - 7 + i, 8) for i in range(7)])
    for places in (first, second):
        for value, (r, c) in zip(bit, places):
            grid[r][c] = value
    grid[size - 8][8] = True

    # Data goes in two-column strips from the right, up and down in turn
    position, upward, column = 0, True, size - 1
    while column > 0:
        if column == 6:
            column -= 1
        for r in (range(size - 1, -1, -1) if upward else range(size)):
            for c in (column, column - 1):
                if grid[r][c] is None:
                    dark = position < len(stream) and stream[position] == "1"
                    grid[r][c] = dark ^ ((r + c) % 2 == 0)  # mask 0
                    position += 1
        upward, column = not upward, column - 2
    return grid


def svg(message):
    grid = matrix(message)
    size = len(grid) + 8  # four white squares on each side
    path = "".join(f"M{c + 4} {r + 4}h1v1h-1z"
                   for r, row in enumerate(grid) for c, dark in enumerate(row) if dark)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
            f'shape-rendering="crispEdges"><rect width="{size}" height="{size}" fill="#fff"/>'
            f'<path d="{path}"/></svg>')
