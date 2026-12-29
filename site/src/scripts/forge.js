// Starts the two 3D pieces on the home page. Three.js is only downloaded when one is needed.
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches || navigator.connection?.saveData;

/** Runs `draw` every frame, but only while `el` is on screen. */
function whileVisible(el, draw) {
	let raf = 0;
	const loop = () => {
		raf = requestAnimationFrame(loop);
		draw();
	};
	new IntersectionObserver(([e]) => {
		cancelAnimationFrame(raf);
		if (e.isIntersecting) loop();
	}).observe(el);
}

function followMouse(el, reel) {
	el.addEventListener('pointermove', (e) => {
		if (e.pointerType !== 'mouse') return;
		const r = el.getBoundingClientRect();
		reel.pointer.set(((e.clientX - r.left) / r.width) * 2 - 1, 1 - ((e.clientY - r.top) / innerHeight) * 2);
	});
	el.addEventListener('pointerleave', () => reel.pointer.set(0, 0));
}

// ── Hero: the loop turns with the mouse. Phones and small screens keep the still picture.
const hero = document.querySelector('.hero');
if (hero && !calm && matchMedia('(hover: hover) and (min-aspect-ratio: 4/5)').matches) {
	const start = async () => {
		const { Reel } = await import('./reel.js');
		const canvas = hero.querySelector('.hero-loop canvas');
		const reel = new Reel(canvas, { json: '/forge/hero.json', images: () => '/forge/hero', sway: [1.5, 0.7] });
		await reel.load();
		followMouse(hero, reel);
		whileVisible(hero, () => reel.render());
		requestAnimationFrame(() => hero.classList.add('is-live'));
	};
	const run = () => start().catch(() => {}); // on failure the still picture simply stays
	if (document.readyState === 'complete') run();
	else addEventListener('load', run, { once: true });
}

// ── How we work: scrolling moves the camera past the four stations.
const process = document.querySelector('#process.is-live');
if (process) {
	const canvas = process.querySelector('.forge-canvas');
	const cards = [...process.querySelectorAll('.step-card')];
	const marks = [...process.querySelectorAll('.forge-nav button')];
	const travel = () => process.offsetHeight - innerHeight;
	// Middle of each quarter of the scroll is the middle of each station
	marks.forEach((m, i) =>
		m.addEventListener('click', () => scrollTo({ top: process.offsetTop + travel() * ((i + 0.5) / 4), behavior: 'smooth' })),
	);

	let active = -1;
	const show = (p) => {
		const i = Math.min(3, Math.floor(p * 4));
		if (i !== active) {
			active = i;
			cards.forEach((c, k) => c.classList.toggle('is-active', k === i));
			marks.forEach((m, k) => m.setAttribute('aria-current', k === i ? 'step' : 'false'));
		}
		marks.forEach((m, k) => m.style.setProperty('--fill', Math.min(1, Math.max(0, p * 4 - k)).toFixed(3)));
	};
	const read = () => Math.min(1, Math.max(0, -process.getBoundingClientRect().top / Math.max(1, travel())));

	/** Scroll position to film position: slow at the stations, quicker in between. */
	const toFilm = (p, stations) => {
		const keys = [[0, 0]];
		stations.forEach(([a, b], i) => keys.push([(i + 0.16) / 4, a], [(i + 0.84) / 4, b]));
		keys.push([1, 1]);
		const k = keys.findIndex(([s]) => s >= p);
		if (k <= 0) return 0;
		const [s0, f0] = keys[k - 1];
		const [s1, f1] = keys[k];
		return s1 === s0 ? f1 : f0 + ((f1 - f0) * (p - s0)) / (s1 - s0);
	};

	show(read());
	addEventListener('scroll', () => show(read()), { passive: true });

	const start = async () => {
		const { Reel, sparks } = await import('./reel.js');
		const reel = new Reel(canvas, {
			json: '/forge/process.json',
			images: (i) => `/forge/p${String(i).padStart(2, '0')}`,
		});
		await reel.load();
		reel.scene.add(sparks([18, -0.3, 1.15]));
		followMouse(process, reel);
		let eased = read();
		whileVisible(process, () => {
			eased += (read() - eased) * 0.12;
			reel.progress = toFilm(eased, reel.data.stations);
			reel.render();
		});
		canvas.classList.add('is-ready');
	};
	new IntersectionObserver(
		([e], io) => {
			if (!e.isIntersecting) return;
			io.disconnect();
			// If anything fails, go back to the normal four-card grid
			start().catch(() => process.classList.remove('is-live'));
		},
		{ rootMargin: '150% 0px' },
	).observe(process);
}
