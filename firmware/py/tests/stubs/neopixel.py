class NeoPixel:
    def __init__(self, pin, n):
        self.pin, self.n, self.pixels, self.writes = pin, n, [(0, 0, 0)] * n, 0

    def __setitem__(self, i, v):
        self.pixels[i] = v

    def write(self):
        self.writes += 1
