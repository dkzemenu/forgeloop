"""ForgeLoop 3D. Renders the pictures, cameras and depth grids used on the home page.
  pip install bpy pillow numpy
  python forge.py process          four stations for "How we work" (add frame numbers to test: process 4 17)
  python forge.py hero             the steel loop behind the headline, wide and tall
"""
import bpy, math, random, sys, os, json
import numpy as np
from mathutils import Vector, Matrix, noise
from PIL import Image
MODE = sys.argv[1]; ONLY = [int(a) for a in sys.argv[2:]]
OUT = os.environ.get('OUT', '../public/forge'); TMP = os.environ.get('TMP_FRAMES', '/tmp/forge'); os.makedirs(OUT, exist_ok=True); os.makedirs(TMP, exist_ok=True)
# DEPTH_ONLY=1 redoes the depth maps without rendering the pictures again
SPP = int(os.environ.get('SPP', 22)); R = random.Random(3)
bpy.ops.wm.read_factory_settings(use_empty=True); S = bpy.context.scene

def mat(name, col=(.1,.1,.1), rough=.5, metal=0, emit=0, bump=0, scale=3, vary=0, hot=False):
    m = bpy.data.materials.new(name); m.use_nodes = True; n, l = m.node_tree.nodes, m.node_tree.links; p = next(x for x in n if x.type == 'BSDF_PRINCIPLED')
    p.inputs['Base Color'].default_value = (*col, 1); p.inputs['Roughness'].default_value = rough; p.inputs['Metallic'].default_value = metal
    if emit and not hot: p.inputs['Emission Color'].default_value = (*col, 1); p.inputs['Emission Strength'].default_value = emit
    if bump or vary or hot:
        g = n.new('ShaderNodeNewGeometry'); t = n.new('ShaderNodeTexNoise'); t.inputs['Scale'].default_value = scale; t.inputs['Detail'].default_value = 7; l.new(g.outputs['Position'], t.inputs['Vector'])
    if bump: b = n.new('ShaderNodeBump'); b.inputs['Strength'].default_value = bump; b.inputs['Distance'].default_value = .06; l.new(t.outputs[0], b.inputs['Height']); l.new(b.outputs[0], p.inputs['Normal'])
    if vary: r = n.new('ShaderNodeMapRange'); r.inputs['From Min'].default_value = .3; r.inputs['From Max'].default_value = .7; r.inputs['To Min'].default_value = rough-vary; r.inputs['To Max'].default_value = rough+vary; l.new(t.outputs[0], r.inputs['Value']); l.new(r.outputs[0], p.inputs['Roughness'])
    if hot:                                             # glowing metal: brightest inside, cooler scale on top
        c = n.new('ShaderNodeValToRGB'); e = c.color_ramp.elements; e[0].position = .32; e[0].color = (.55,.035,.0,1); e[1].position = .68; e[1].color = (1,.50,.09,1); k = e.new(.5); k.color = (1,.19,.012,1)
        l.new(t.outputs[0], c.inputs[0]); l.new(c.outputs[0], p.inputs['Emission Color']); p.inputs['Emission Strength'].default_value = emit
    return m
IRON = mat('iron', (.055,.055,.058), .5, .9, bump=.35, scale=5, vary=.12); STEEL = mat('steel', (.30,.30,.31), .3, 1, bump=.08, scale=9, vary=.1)
POL = mat('pol', (.82,.82,.84), .2, 1, vary=.04, scale=4); FLOOR = mat('floor', (.028,.028,.029), .34, .0, bump=.05, scale=1.2, vary=.14); PLINTH = mat('plinth', (.05,.05,.052), .6, 0, bump=.12, scale=8)
ROCK = mat('rock', (.13,.125,.12), .75, .35, bump=.9, scale=3.2); LINE = mat('line', (1,1,1), emit=5); SOFT = mat('soft', (1,1,1), emit=1.1); TUBE = mat('tube', (1,.98,.95), emit=9)
HOT = mat('hot', (.02,.01,.01), .6, .3, emit=2.0, bump=.4, scale=2.6, hot=True); WALL = mat('wall', (.02,.02,.021), .7, 0, bump=.1); BLACK = mat('black', (.008,.008,.008), .5, .4)

def mesh(name, V, F, m, bevel=0, seg=3):
    me = bpy.data.meshes.new(name); me.from_pydata([tuple(v) for v in V], [], F); me.materials.append(m); o = bpy.data.objects.new(name, me); S.collection.objects.link(o)
    if bevel:
        b = o.modifiers.new('b', 'BEVEL'); b.width = bevel; b.segments = seg; b.limit_method = 'ANGLE'; b.angle_limit = .5
        for p in me.polygons: p.use_smooth = True
        o.modifiers.new('n', 'WEIGHTED_NORMAL')
    return o
def box(x, y, z, w, d, h, m, bevel=.02): # centre x,y, bottom z
    V = [(x+a*w/2, y+b*d/2, z+c*h) for c in (0,1) for a, b in ((-1,-1),(1,-1),(1,1),(-1,1))]
    return mesh('box', V, [(3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)], m, bevel)
def cyl(x, y, z, r, h, m, n=64, bevel=.02):
    V = [(x+r*math.cos(i*2*math.pi/n), y+r*math.sin(i*2*math.pi/n), z+c*h) for c in (0,1) for i in range(n)]
    return mesh('cyl', V, [tuple(range(n))[::-1], tuple(range(n, 2*n))]+[(i,(i+1)%n,n+(i+1)%n,n+i) for i in range(n)], m, bevel)
def rod(a, b, r, m, n=8):
    a, b = Vector(a), Vector(b); d = b-a; u = d.orthogonal().normalized(); v = d.cross(u).normalized()
    V = [p+(u*math.cos(i*2*math.pi/n)+v*math.sin(i*2*math.pi/n))*r for p in (a, b) for i in range(n)]
    return mesh('rod', V, [tuple(range(n))[::-1], tuple(range(n, 2*n))]+[(i,(i+1)%n,n+(i+1)%n,n+i) for i in range(n)], m)
def ball(c, r, m):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=c, segments=16, ring_count=8); bpy.context.object.data.materials.append(m)
def sweep(path, w, d, m, bevel=.05, closed=True, tw=0):      # rectangular band along a path in the x/z plane; w = radial, d = depth in y
    n = len(path); V = []
    for i, p in enumerate(path):
        t = (path[(i+1) % n]-path[i-1]).normalized(); o = Vector((t.z, 0, -t.x)); V += [p+o*w/2+Vector((0,-d/2,0)), p+o*w/2+Vector((0,d/2,0)), p-o*w/2+Vector((0,d/2,0)), p-o*w/2+Vector((0,-d/2,0))]
    F = [(4*i+k, 4*i+(k+1)%4, 4*((i+1)%n)+(k+1)%4, 4*((i+1)%n)+k) for i in range(n) for k in range(4)]
    o = mesh('band', V, F, m, bevel, 4); bpy.context.view_layer.objects.active = o; return o
# the logo mark, from favicon.svg: a slanted bar over a pointed wedge, joined by a small overlap
MARK = [[(4.5,3),(8,3),(5.3,7.62),(2,7.5)], [(4.75,7.38),(9,7.5),(3,11)]]
def bolt(c, h, depth, m, bevel=.05):
    k = h/8; c = Vector(c)
    for part in MARK:
        P = [((x-5.5)*k, -(y-7)*k) for x, y in part]; n = len(P)
        V = [c+Vector((x, s*depth/2, z)) for s in (-1, 1) for x, z in P]
        o = mesh('bolt', V, [tuple(range(n))[::-1], tuple(range(n, 2*n))]+[(i,(i+1)%n,n+(i+1)%n,n+i) for i in range(n)], m, bevel); o.data.validate()
        import bmesh; b = bmesh.new(); b.from_mesh(o.data); bmesh.ops.recalc_face_normals(b, faces=b.faces); b.to_mesh(o.data); b.free()
def bolt_lines(c, h, depth, r, m):
    k = h/8; c = Vector(c); P = [(4.5,3),(8,3),(5.3,7.5),(9,7.5),(3,11),(4.7,7.5),(2,7.5)]; P = [((x-5.5)*k, -(y-7)*k) for x, y in P]
    for i, (x, z) in enumerate(P):
        X, Z = P[(i+1) % len(P)]
        for s in (-1, 1): rod(c+Vector((x, s*depth/2, z)), c+Vector((X, s*depth/2, Z)), r, m); ball(c+Vector((x, s*depth/2, z)), r*2.6, m)
        rod(c+Vector((x, -depth/2, z)), c+Vector((x, depth/2, z)), r*.7, m)
def area(loc, look, e, sx, sy, col=(1,1,1)):
    L = bpy.data.lights.new('a', 'AREA'); L.energy = e; L.shape = 'RECTANGLE'; L.size = sx; L.size_y = sy; L.color = col
    o = bpy.data.objects.new('a', L); o.location = loc; o.rotation_euler = (Vector(look)-Vector(loc)).to_track_quat('-Z', 'Y').to_euler(); S.collection.objects.link(o); o.visible_camera = False
def point(loc, e, r, col):
    L = bpy.data.lights.new('p', 'POINT'); L.energy = e; L.shadow_soft_size = r; L.color = col; o = bpy.data.objects.new('p', L); o.location = loc; S.collection.objects.link(o)
w = bpy.data.worlds.new('w'); S.world = w; w.use_nodes = True; next(x for x in w.node_tree.nodes if x.type == 'BACKGROUND').inputs[0].default_value = (.0016,.0016,.0018,1)
cam = bpy.data.cameras.new('c'); co = bpy.data.objects.new('c', cam); S.collection.objects.link(co); S.camera = co; cam.sensor_fit = 'HORIZONTAL'
S.render.engine = 'CYCLES'; c = S.cycles; c.samples = SPP; c.use_denoising = True; c.denoiser = 'OPENIMAGEDENOISE'; c.max_bounces = 4; c.sample_clamp_indirect = 3; c.seed = 1; c.use_adaptive_sampling = True; c.adaptive_threshold = .05; c.caustics_reflective = False
S.render.use_persistent_data = True; S.render.image_settings.file_format = 'PNG'; S.view_settings.view_transform = 'AgX'; S.view_settings.look = 'AgX - Medium High Contrast'; S.view_settings.exposure = float(os.environ.get('EXP', 0))
def lookat(p, a): p, a = Vector(p), Vector(a); return Matrix.Translation(p) @ (a-p).to_track_quat('-Z', 'Y').to_matrix().to_4x4()

def shoot(M, W, H, fov, pool, near, far, name, q=82):
    """Saves name.webp (picture) and name-d.webp (depth, 8-bit inverse distance, one pixel per pool x pool block)."""
    cam.angle_x = math.radians(fov); S.render.resolution_x, S.render.resolution_y = W, H; co.matrix_world = M; bpy.context.view_layer.update()
    tx = math.tan(math.radians(fov/2)); ty = tx*H/W; dg = bpy.context.evaluated_depsgraph_get(); p = M.translation; r = M.to_3x3(); half = 2 if W > 1200 else 1
    w, h = W//half, H//half; z = np.full((h, w), float(far)); X, Y, Z = (np.array(r.col[k]) for k in range(3)); cast = S.ray_cast
    for j in range(h):
        D = np.outer(((np.arange(w)+.5)/w*2-1)*tx, X)+(1-(j+.5)/h*2)*ty*Y-Z; L = np.linalg.norm(D, axis=1); D /= L[:, None]; row = z[j]
        for i, d in enumerate(D.tolist()):
            hit, loc, *_ = cast(dg, p, d, distance=far*1.5)
            if hit: row[i] = (loc-p).length/L[i]
    k = pool//half; gh, gw = h//k, w//k; z = z[:gh*k, :gw*k].reshape(gh, k, gw, k).min((1, 3)); e = np.pad(z, 1, 'edge')   # nearest hit in each block, so thin lines keep their depth
    z = np.min([e[a:a+gh, b:b+gw] for a in range(3) for b in range(3)], axis=0)
    v = (1/np.clip(z, near, far)-1/far)/(1/near-1/far); Image.fromarray(np.round(v*255).astype('uint8')).convert('RGB').save(f'{OUT}/{name}-d.webp', lossless=True, method=6)
    if not os.environ.get('DEPTH_ONLY'):
        S.render.filepath = f'{TMP}/{name}.png'; bpy.ops.render.render(write_still=True); Image.open(S.render.filepath).convert('RGB').save(f'{OUT}/{name}.webp', quality=q, method=6)
    print('FRAME', name, flush=True)
    return dict(cam=[round(M[a][b], 5) for b in range(4) for a in range(4)]), dict(grid=[gw, gh], tan=[tx, ty], near=near, far=far)

if MODE == 'process':
    X = [0, 9, 18, 27.5]; C = 2.35
    box(14, 2, -1, 90, 40, 1, FLOOR, 0); box(14, 9, 0, 90, .4, 12, WALL, 0)
    for x in np.arange(-16, 46, 3): box(x, 8.5, 0, .35, .6, 12, BLACK, .03)
    for x in np.arange(-14.5, 46, 6): box(x, 8.7, 2.1, 1.7, .06, .05, SOFT, 0)
    for y in (-.75, .75): box(13, y, .02, 60, .1, .12, STEEL, .01)
    for x in np.arange(-14, 40, .9): box(x, 0, 0, .28, 2.2, .06, BLACK, .01)
    for x in X: box(x, .9, 6.4, 3.4, .09, .09, TUBE, 0); box(x, .9, 6.5, 3.7, .3, .16, BLACK, .02); [rod((x+d, .9, 6.6), (x+d, .9, 12), .015, BLACK) for d in (-1.4, 1.4)]
    def base(x, r=1.35, h=.75): box(x, 0, .16, 2.5, 1.9, .22, IRON, .04); cyl(x, 0, .38, r, h-.2, PLINTH, 80, .04); cyl(x, 0, .38+h-.2, r-.06, .05, STEEL, 80, .015)
    # 1. Discovery: the raw block, being measured
    x = X[0]; base(x)
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=5, radius=1, location=(0,0,0)); o = bpy.context.object; o.data.materials.append(ROCK)
    for v in o.data.vertices:
        p = v.co.normalized(); q = Vector([math.copysign(abs(a)**.55, a) for a in p]); f = 1+.16*noise.noise(p*1.6+Vector((3,1,7)))+.07*noise.noise(p*4)
        facet = .05*noise.cell(p*3.1); v.co = Vector((q.x*.86, q.y*.72, q.z*1.02))*(f+facet)
    o.location = (x, 0, C-.02); o.rotation_euler = (.03, .05, .35)
    a, b, z0, z1 = 1.35, 1.05, 1.2, 3.65
    for s in (-1, 1):
        for t in (-1, 1): rod((x+s*a, t*b, z0), (x+s*a, t*b, z1), .012, LINE)
        for z in (z0, z1): rod((x-a, s*b, z), (x+a, s*b, z), .012, LINE); rod((x+s*a, -b, z), (x+s*a, b, z), .012, LINE)
    for i in range(25): L = .22 if i % 6 == 0 else .1; rod((x+a+.12, -b, z0+i*(z1-z0)/24), (x+a+.12+L, -b, z0+i*(z1-z0)/24), .008, LINE)
    rod((x-a, -b, 2.5), (x+a, -b, 2.5), .009, LINE); rod((x-a, -b, 2.5), (x-a, b, 2.5), .009, LINE); rod((x+a, -b, 2.5), (x+a, b, 2.5), .009, LINE)
    box(x+1.95, .3, .16, .3, .3, 3.9, IRON, .03); box(x+1.6, .3, 3.95, 1, .22, .16, STEEL, .02)
    # 2. Architecture: the drawing, before any metal
    x = X[1]; base(x)
    for i in range(-5, 6): L = math.sqrt(1.15**2-(i*.2)**2); rod((x+i*.2, -L, .985), (x+i*.2, L, .985), .005, SOFT); rod((x-L, i*.2, .985), (x+L, i*.2, .985), .005, SOFT)
    bolt_lines((x, 0, C+.05), 2.3, .5, .014, LINE)
    for z in (C+1.2, C-.09, C-1.1): rod((x-1.7, -.25, z), (x+1.7, -.25, z), .004, SOFT)
    for q in (-1.0, .72, 1.0): rod((x+q, -.25, 1), (x+q, -.25, 3.95), .004, SOFT)
    rod((x-1.55, -.25, C-1.1), (x-1.55, -.25, C+1.2), .01, LINE); [rod((x-1.64, -.25, z), (x-1.46, -.25, z), .01, LINE) for z in (C-1.1, C+1.2)]
    # 3. Build: hot metal in the press
    x = X[2]; box(x, 0, .16, 3.4, 2.2, .5, IRON, .05); box(x, 0, .66, 1.9, 1.4, .32, STEEL, .04)
    for s in (-1, 1): box(x+s*1.95, .55, .3, .55, .8, 5.2, IRON, .05); cyl(x+s*1.2, .55, 3.7, .11, 1.5, POL, 32, .01); box(x+s*1.95, .1, 1.2, .2, .15, .8, STEEL, .02)
    box(x, .55, 5.1, 4.6, 1.1, .8, IRON, .06); box(x, .35, 3.62, 2.9, 1.0, .5, IRON, .05); cyl(x, .5, 4.1, .32, 1.05, POL, 48, .02); box(x, .1, 3.5, 1.5, .9, .14, STEEL, .02)
    for i in range(5): cyl(x-1.4+i*.7, -.02, 5.35, .07, .02, STEEL, 24, 0)
    bolt((x, 0, C-.16), 2.3, .55, HOT, .06)
    point((x-.1, -1.1, 2.3), 170, .5, (1,.30,.06)); point((x, .9, 1.7), 60, .4, (1,.28,.05))
    # 4. Launch: finished, polished, standing in the loop
    x = X[3]; base(x, 1.5); P = [Vector((x+2.05*math.cos(t), .1, C+.55+2.05*math.sin(t))) for t in np.linspace(0, 2*math.pi, 160, False)]
    sweep(P, .26, .5, IRON, .03); P = [Vector((x+1.9*math.cos(t), -.02, C+.55+1.9*math.sin(t))) for t in np.linspace(0, 2*math.pi, 160, False)]; sweep(P, .025, .1, TUBE, 0)
    bolt((x, 0, C+.55), 2.45, .5, POL, .05)
    area((x-1.5, -13, 5.2), (x, 0, 2.9), 900, 7, 2.6); area((x+5, -9, 1.2), (x, 0, 2.9), 160, 1.2, 4)
    for i, x in enumerate(X):
        area((x, .5, 6.2), (x, 0, 1), [330, 90, 120, 200][i], 3.2, .5); area((x-4.2, -3.2, 4.2), (x, 0, 2.2), [420, 45, 50, 260][i], .8, 3.2); area((x+3.6, 3.4, 3.6), (x, 0, 2.2), [260, 60, 90, 300][i], .5, 3.4)
    D, T, A, RAD = 8, 5, math.radians(17), 8.0; pts = []                              # frames per station, frames between, swing, distance
    N = 4*D+3*T
    ks = []
    for x in X:
        for a in (-A, A): ks.append((Vector((x+RAD*math.sin(a), -RAD*math.cos(a), 2.75)), Vector((x+a*.7, 0, 2.55))))
    tk, t = [], 0
    for i in range(4): tk += [t, t+D-1]; t += D-1+T+1
    tot = tk[-1]
    def ev(ch, t):                                       # smooth curve through the key cameras
        k = min(max(np.searchsorted(tk, t, 'right')-1, 0), len(tk)-2); h = tk[k+1]-tk[k]; u = (t-tk[k])/h
        def m(j): a, b = max(j-1, 0), min(j+1, len(tk)-1); return (ks[b][ch]-ks[a][ch])/(tk[b]-tk[a])*h
        return ks[k][ch]*(2*u**3-3*u*u+1)+m(k)*(u**3-2*u*u+u)+ks[k+1][ch]*(-2*u**3+3*u*u)+m(k+1)*(u**3-u*u)
    N = tot+1
    print('frames', N)
    for i in ONLY or range(N):
        fr, meta = shoot(lookat(ev(0, i), ev(1, i)), 1000, 900, 50, 3, 4.5, 20, f'p{i:02d}', 80); json.dump(fr, open(f'{TMP}/p{i:02d}.json', 'w')); json.dump(meta, open(f'{TMP}/meta.json', 'w'))
    fs = [f'{TMP}/p{i:02d}.json' for i in range(N)]
    if all(map(os.path.exists, fs)): json.dump(dict(**json.load(open(f'{TMP}/meta.json')), stations=[[tk[2*i]/tot, tk[2*i+1]/tot] for i in range(4)], frames=[json.load(open(f)) for f in fs]), open(f'{OUT}/process.json', 'w'))
else:
    def stadium(hx, hz, r, n=260):                       # rounded loop with straight sides, evenly spaced
        P = []
        for cx, cz, a0 in ((hx-r, hz-r, 0), (r-hx, hz-r, 90), (r-hx, r-hz, 180), (hx-r, r-hz, 270)): P += [Vector((cx+r*math.cos(math.radians(a0+a)), 0, cz+r*math.sin(math.radians(a0+a)))) for a in np.linspace(0, 90, 40)]
        Q = [P[0]]; [Q.append(p) for p in P[1:] if (p-Q[-1]).length > 1e-4]; L = np.cumsum([0]+[(Q[(i+1) % len(Q)]-Q[i]).length for i in range(len(Q))]); out = []
        for s in np.linspace(0, L[-1], n, False): i = np.searchsorted(L, s, 'right')-1; out.append(Q[i].lerp(Q[(i+1) % len(Q)], (s-L[i])/(L[i+1]-L[i])))
        return out
    FORGED = mat('forged', (.11,.11,.115), .36, 1, bump=.55, scale=2.2, vary=.13)
    n = FORGED.node_tree.nodes; l = FORGED.node_tree.links; p = next(x for x in n if x.type == 'BSDF_PRINCIPLED')
    which = [('hero', 5.55, 3.25, 3.25, (3.9, -2.55), 1920, 1160, 52, 4), ('hero-tall', 2.15, 4.6, 2.15, (1.2, -4.0), 800, 1640, 22.8, 4)]
    metas = {}
    for name, hx, hz, r, hot, W, H, fov, pool in which:
        for o in list(S.collection.objects):
            if o != co: bpy.data.objects.remove(o)
        g = n.new('ShaderNodeNewGeometry'); d = n.new('ShaderNodeVectorMath'); d.operation = 'DISTANCE'; d.inputs[1].default_value = (hot[0], 0, hot[1]); l.new(g.outputs['Position'], d.inputs[0])   # one stretch is still hot
        c = n.new('ShaderNodeValToRGB'); e = c.color_ramp.elements; e[0].position = 0; e[0].color = (1,.42,.06,1); e[1].position = 1; e[1].color = (0,0,0,1); k = e.new(.35); k.color = (.9,.16,.008,1); k = e.new(.7); k.color = (.16,.010,0,1)
        q = n.new('ShaderNodeMapRange'); q.inputs['From Max'].default_value = 2.5; l.new(d.outputs['Value'], q.inputs['Value']); l.new(q.outputs[0], c.inputs[0]); l.new(c.outputs[0], p.inputs['Emission Color']); p.inputs['Emission Strength'].default_value = 1.7
        o = sweep(stadium(hx, hz, r), .62, 1.5, FORGED, .09)
        area((-8, -3.5, 7), (-2, 0, 1), 2600, 6, 1); area((7, 2.6, 6), (3, 0, 2), 1500, 4, .5); area((-7, 2.4, -5), (-3, 0, -2), 800, 4, .5); area((0, -9, 0), (0, 0, 0), 130, 9, 3)
        point((hot[0]-.4, -.9, hot[1]+.5), 60, .5, (1,.28,.05)); point((hot[0], 2.4, hot[1]), 90, .5, (1,.28,.05))
        fr, meta = shoot(lookat((.0, -13.2 if name == 'hero' else -13.4, .55), (0, 0, 0)), W, H, fov, pool, 10, 20, name, 80); metas[name] = dict(**meta, frames=[fr])
    json.dump(metas['hero'], open(f'{OUT}/hero.json', 'w'))
