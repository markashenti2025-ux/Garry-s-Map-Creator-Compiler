"""Part shapes, the same convex faces Map Creator uses (sh_shapes.lua)."""
import math


def _sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def _dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def shape_faces(shape, h):
    """Faces of a shape with half-size h = (x, y, z).
    Returns a list of dicts: pts (list of points, counter-clockwise seen from outside), n (outward normal)."""
    x, y, z = h
    f = []
    V = lambda a, b, c: (a, b, c)
    if shape == "wedge":
        f.append([V(-x, -y, -z), V(x, -y, -z), V(x, y, -z), V(-x, y, -z)])
        f.append([V(-x, -y, -z), V(-x, y, -z), V(-x, y, z), V(-x, -y, z)])
        f.append([V(-x, -y, z), V(-x, y, z), V(x, y, -z), V(x, -y, -z)])
        f.append([V(-x, -y, -z), V(x, -y, -z), V(-x, -y, z)])
        f.append([V(-x, y, -z), V(-x, y, z), V(x, y, -z)])
    elif shape == "corner":
        top = V(-x, -y, z)
        f.append([V(-x, -y, -z), V(x, -y, -z), V(x, y, -z), V(-x, y, -z)])
        f.append([V(-x, -y, -z), V(-x, y, -z), top])
        f.append([V(-x, -y, -z), V(x, -y, -z), top])
        f.append([V(x, -y, -z), V(x, y, -z), top])
        f.append([V(-x, y, -z), V(x, y, -z), top])
    elif shape == "cylinder":
        N = 24
        ring = [(math.cos(k / N * math.pi * 2) * x, math.sin(k / N * math.pi * 2) * y) for k in range(N)]
        top, bot = [], []
        for k in range(N):
            a, b = ring[k], ring[(k + 1) % N]
            f.append([V(a[0], a[1], -z), V(b[0], b[1], -z), V(b[0], b[1], z), V(a[0], a[1], z)])
            top.append(V(a[0], a[1], z))
            bot.append(V(ring[N - 1 - k][0], ring[N - 1 - k][1], -z))
        f.append(top)
        f.append(bot)
    elif shape == "sphere":
        R, N = 8, 12

        def P(i, j):
            th = -math.pi / 2 + i / R * math.pi
            ph = j / N * math.pi * 2
            return V(math.cos(th) * math.cos(ph) * x, math.cos(th) * math.sin(ph) * y, math.sin(th) * z)
        for i in range(R):
            for j in range(N):
                if i == 0:
                    f.append([V(0, 0, -z), P(1, j + 1), P(1, j)])
                elif i == R - 1:
                    f.append([P(R - 1, j), P(R - 1, j + 1), V(0, 0, z)])
                else:
                    f.append([P(i, j), P(i, j + 1), P(i + 1, j + 1), P(i + 1, j)])
    else:
        f.append([V(-x, -y, z), V(x, -y, z), V(x, y, z), V(-x, y, z)])
        f.append([V(-x, y, -z), V(x, y, -z), V(x, -y, -z), V(-x, -y, -z)])
        f.append([V(x, -y, -z), V(x, y, -z), V(x, y, z), V(x, -y, z)])
        f.append([V(-x, y, -z), V(-x, -y, -z), V(-x, -y, z), V(-x, y, z)])
        f.append([V(x, y, -z), V(-x, y, -z), V(-x, y, z), V(x, y, z)])
        f.append([V(-x, -y, -z), V(x, -y, -z), V(x, -y, z), V(-x, -y, z)])

    allp = [p for pts in f for p in pts]
    mid = tuple(sum(p[i] for p in allp) / max(len(allp), 1) for i in range(3))
    out = []
    for pts in f:
        n = [0.0, 0.0, 0.0]
        c = [0.0, 0.0, 0.0]
        for i in range(len(pts)):
            a, b = pts[i], pts[(i + 1) % len(pts)]
            n[0] += (a[1] - b[1]) * (a[2] + b[2])
            n[1] += (a[2] - b[2]) * (a[0] + b[0])
            n[2] += (a[0] - b[0]) * (a[1] + b[1])
            for k in range(3):
                c[k] += a[k]
        c = tuple(v / len(pts) for v in c)
        ln = math.sqrt(_dot(n, n))
        if ln < 1e-9:
            continue
        n = tuple(v / ln for v in n)
        if _dot(n, _sub(c, mid)) < 0:
            n = tuple(-v for v in n)
            pts = list(reversed(pts))
        out.append({"pts": pts, "n": n})
    return out
