// Plays pre-rendered pictures as 3D. Each picture has a camera and a depth grid,
// so it can be placed back in space and looked at from a slightly different angle.
// Coordinates are Blender's: x right, y away from the viewer, z up.
import * as THREE from 'three';

const BG = 10 / 255; // page black, so the picture melts into the section

const vertexShader = /* glsl */ `
	uniform sampler2D depth; uniform vec2 grid, tanFov; uniform float near, far;
	varying vec3 vSeen; // this point as the original camera saw it
	void main() {
		int i = gl_VertexID, w = int(grid.x);
		ivec2 cell = ivec2(i % w, i / w);
		float inv = mix(1.0 / far, 1.0 / near, texelFetch(depth, cell, 0).r);
		vec2 ndc = (vec2(cell) + 0.5) / grid * 2.0 - 1.0;
		vSeen = vec3(ndc * tanFov, -1.0) / inv;
		gl_Position = projectionMatrix * modelViewMatrix * vec4(vSeen, 1.0);
	}`;
const fragmentShader = /* glsl */ `
	uniform sampler2D map; uniform vec2 tanFov; uniform float opacity;
	varying vec3 vSeen;
	void main() {
		// Look the colour up through the original camera. Interpolating uv instead bends it at every edge.
		vec2 uv = vSeen.xy / -vSeen.z / tanFov * 0.5 + 0.5;
		gl_FragColor = vec4(texture2D(map, uv).rgb * ${(1 - BG).toFixed(4)} + ${BG.toFixed(4)}, opacity);
	}`;

/** The host can drop a request now and then, so try a few times before giving up. */
async function retry(task, tries = 4) {
	for (let n = 1; ; n++) {
		try {
			return await task();
		} catch (error) {
			if (n === tries) throw error;
			await new Promise((r) => setTimeout(r, 600 * 2 ** n));
		}
	}
}

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

export class Reel {
	/** @param {HTMLCanvasElement} canvas @param {{ json: string, images: (i: number) => string, sway?: [number, number] }} source */
	constructor(canvas, source) {
		this.canvas = canvas;
		this.source = source;
		this.sway = source.sway ?? [0.3, 0.15];
		this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
		this.renderer.autoClear = false;
		this.renderer.setClearColor(new THREE.Color().setRGB(BG, BG, BG, THREE.SRGBColorSpace));
		this.camera = new THREE.PerspectiveCamera(50, 1, 0.2, 300);
		this.pointer = new THREE.Vector2();
		this.look = new THREE.Vector2();
		this.progress = 0;
		this.scene = new THREE.Scene(); // live objects drawn on top
		this.observer = new ResizeObserver(() => this.resize());
		this.observer.observe(canvas);
		this.resize();
	}

	async load() {
		const data = (this.data = await retry(async () => {
			const res = await fetch(this.source.json);
			if (!res.ok) throw new Error(`${this.source.json}: ${res.status}`);
			return res.json();
		}));
		const [gx, gy] = data.grid;
		const index = new Uint32Array((gx - 1) * (gy - 1) * 6);
		for (let j = 0, n = 0; j < gy - 1; j++)
			for (let i = 0; i < gx - 1; i++) {
				const k = j * gx + i;
				index.set([k, k + 1, k + gx, k + 1, k + gx + 1, k + gx], n);
				n += 6;
			}
		// One grid for every picture. The shader works the positions out from the depth map.
		const geometry = new THREE.BufferGeometry();
		geometry.setAttribute('position', new THREE.BufferAttribute(new Uint8Array(gx * gy * 3), 3));
		geometry.setIndex(new THREE.BufferAttribute(index, 1));
		this.frames = data.frames.map((f) => {
			const matrix = new THREE.Matrix4().fromArray(f.cam);
			const position = new THREE.Vector3();
			const quaternion = new THREE.Quaternion();
			matrix.decompose(position, quaternion, new THREE.Vector3());
			return { matrix, position, quaternion, texture: null, depth: null };
		});
		this.mesh = new THREE.Mesh(
			geometry,
			new THREE.ShaderMaterial({
				vertexShader,
				fragmentShader,
				transparent: true,
				side: THREE.DoubleSide,
				uniforms: {
					map: { value: null },
					depth: { value: null },
					grid: { value: new THREE.Vector2(gx, gy) },
					opacity: { value: 1 },
					tanFov: { value: new THREE.Vector2(...data.tan) },
					near: { value: data.near },
					far: { value: data.far },
				},
			}),
		);
		this.mesh.frustumCulled = false;
		this.mesh.matrixAutoUpdate = false;
		this.stage = new THREE.Scene().add(this.mesh);

		await retry(() => this.picture(0));
		this.rest = this.loadRest(); // the first picture is enough to start
	}

	async picture(i) {
		const url = this.source.images(i);
		const loader = new THREE.TextureLoader();
		const [texture, depth] = await Promise.all([loader.loadAsync(`${url}.webp`), loader.loadAsync(`${url}-d.webp`)]);
		for (const t of [texture, depth]) t.generateMipmaps = false;
		texture.minFilter = THREE.LinearFilter;
		depth.minFilter = depth.magFilter = THREE.NearestFilter;
		Object.assign(this.frames[i], { depth, texture });
	}

	async loadRest() {
		const waiting = new Set(this.frames.keys());
		waiting.delete(0);
		// Every fourth picture first, so scrolling works everywhere early. Then the ones nearest the visitor.
		const next = () => {
			const here = this.progress * (this.frames.length - 1);
			const cost = (i) => (i % 4 ? 1000 : 0) + Math.abs(i - here);
			const i = [...waiting].reduce((a, b) => (cost(b) < cost(a) ? b : a));
			waiting.delete(i);
			return i;
		};
		const worker = async () => {
			while (waiting.size) {
				const i = next();
				await retry(() => this.picture(i)).catch(() => {}); // still missing: its neighbour stands in
			}
		};
		await Promise.all(Array.from({ length: 4 }, worker));
	}

	resize() {
		const { clientWidth: w, clientHeight: h } = this.canvas;
		if (!w || !h) return;
		this.renderer.setPixelRatio(Math.min(devicePixelRatio, 1.75));
		this.renderer.setSize(w, h, false);
		this.aspect = w / h;
	}

	nearest(i) {
		for (let d = 0; d < this.frames.length; d++) {
			if (this.frames[i - d]?.texture) return i - d;
			if (this.frames[i + d]?.texture) return i + d;
		}
		return 0;
	}

	place(i, opacity) {
		const f = this.frames[this.nearest(i)];
		const u = this.mesh.material.uniforms;
		this.mesh.matrix.copy(f.matrix);
		this.mesh.matrixWorld.copy(f.matrix);
		u.map.value = f.texture;
		u.depth.value = f.depth;
		u.opacity.value = opacity;
		this.renderer.clearDepth();
		this.renderer.render(this.stage, this.camera);
	}

	render() {
		if (!this.frames?.[0].texture || !this.aspect) return;
		const { camera, frames } = this;
		const last = frames.length - 1;
		const f = clamp(this.progress, 0, 1) * last;
		const i = Math.max(0, Math.min(Math.floor(f), last - 1));
		const t = f - i;
		const a = frames[i];
		const b = frames[Math.min(i + 1, last)];

		this.look.lerp(this.pointer, 0.05);
		camera.position.lerpVectors(a.position, b.position, t);
		camera.quaternion.slerpQuaternions(a.quaternion, b.quaternion, t);
		camera.translateX(this.look.x * this.sway[0]);
		camera.translateY(this.look.y * this.sway[1]);
		const [tx, ty] = this.data.tan;
		camera.aspect = this.aspect;
		camera.fov = 2 * Math.atan(Math.min(ty, tx / this.aspect) * 0.97) * THREE.MathUtils.RAD2DEG;
		camera.updateProjectionMatrix();

		const fade = THREE.MathUtils.smoothstep(t, 0.15, 0.85);
		this.renderer.clear();
		if (fade < 1) this.place(i, 1);
		if (fade > 0) this.place(i + 1, fade);
		if (this.scene.children.length) this.renderer.render(this.scene, camera);
	}

	dispose() {
		this.observer.disconnect();
		this.frames?.forEach((f) => (f.texture?.dispose(), f.depth?.dispose()));
		this.mesh?.geometry.dispose();
		this.renderer.dispose();
	}
}

/** Real-time sparks. They fall behind the press columns because the pictures write depth. */
export function sparks(origin, count = 90) {
	const seed = new Float32Array(count * 4).map(() => Math.random());
	const geometry = new THREE.BufferGeometry();
	geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(count * 3), 3));
	geometry.setAttribute('seed', new THREE.BufferAttribute(seed, 4));
	const material = new THREE.ShaderMaterial({
		transparent: true,
		depthWrite: false,
		blending: THREE.AdditiveBlending,
		uniforms: { time: { value: 0 }, origin: { value: new THREE.Vector3(...origin) }, scale: { value: 1 } },
		vertexShader: /* glsl */ `
			attribute vec4 seed; uniform float time, scale; uniform vec3 origin; varying float life;
			void main() {
				float t = fract(time * (0.35 + seed.x * 0.4) + seed.y);
				float a = seed.z * 6.2832, s = 0.5 + seed.w * 1.5, age = t * 1.5;
				vec3 p = origin + vec3(cos(a) * s * age, sin(a) * s * age * 0.6, (1.2 + seed.x * 2.4) * age - 2.6 * age * age);
				p.z = max(p.z, 0.05);
				life = 1.0 - t;
				vec4 v = modelViewMatrix * vec4(p, 1.0);
				gl_Position = projectionMatrix * v;
				gl_PointSize = scale * (0.018 + seed.w * 0.03) / -v.z;
			}`,
		fragmentShader: /* glsl */ `
			varying float life;
			void main() {
				float d = smoothstep(0.5, 0.0, length(gl_PointCoord - 0.5));
				gl_FragColor = vec4(mix(vec3(1.0, 0.25, 0.03), vec3(1.0, 0.75, 0.4), life), d * life);
			}`,
	});
	const points = new THREE.Points(geometry, material);
	points.frustumCulled = false;
	points.onBeforeRender = (renderer, _s, camera) => {
		material.uniforms.time.value = performance.now() / 1000;
		material.uniforms.scale.value = renderer.domElement.height * camera.projectionMatrix.elements[5];
	};
	return points;
}
