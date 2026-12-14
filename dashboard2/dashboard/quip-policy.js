export const policy = {
  frequency: { min: 10, max: 180, initial: 60 },
  distance: { min: 0, max: 20, initial: 3 },
  pollMs: 500, jitter: 0.25, probability: 0.85, eventProbability: 0.65,
  cooldownMs: 5 * 60 * 1000, maxStepMeters: 1, manualQuietMs: 10000,
  weights: { "General patrol": 12, University: 4, Rare: 0.5 },
};

export function chooseClip(clips, history, events, random = Math.random) {
  const eligible = clips.filter(c => !history.includes(c.file) && c.category !== "Presentation");
  const observed = eligible.filter(c => c.event && events.includes(c.event));
  const pick = list => list[Math.floor(random() * list.length)];
  if (observed.length && random() < policy.eventProbability) return pick(observed);
  const groups = Object.entries(policy.weights).map(([category, weight]) =>
    ({ weight, clips: eligible.filter(c => c.category === category && !c.event) }))
    .filter(g => g.weight > 0 && g.clips.length);
  let roll = random() * groups.reduce((sum, group) => sum + group.weight, 0);
  for (const group of groups) {
    roll -= group.weight;
    if (roll < 0) return pick(group.clips);
  }
}

export class QuipMemory {
  constructor(history = {}) {
    this.history = history;
  }

  remember(file, now = Date.now()) {
    this.history[file] = now;
  }

  next(clips, category, events = [], now = Date.now()) {
    const available = clips.filter(c => this.history[c.file] == null || now - this.history[c.file] >= policy.cooldownMs);
    let clip;
    if (category === "patrol") {
      clip = chooseClip(available, [], events);
    } else {
      const choices = available.filter(c => c.category === "Security and incidents" &&
        (category === "warning") === c.line.toLowerCase().includes("leave"));
      clip = choices[Math.floor(Math.random() * choices.length)];
    }
    if (clip) this.remember(clip.file, now);
    return clip;
  }
}

export class QuipScheduler {
  settings = { enabled: false, courtesy: true, frequency: policy.frequency.initial, distance: policy.distance.initial };
  memory = new QuipMemory();
  reset() { this.previous = null; this.travel = 0; this.block = null; }
  courtesy(sample, clips, now) {
    if (!this.settings.courtesy || !sample.goal_id || !Number.isFinite(sample.blocked_at)) {
      this.block = null;
      return;
    }
    const previous = this.block;
    if (!previous || previous.goal !== sample.goal_id || now - previous.last > 2500 ||
        sample.blocked_at < previous.stamp || Math.hypot(sample.x - previous.x, sample.y - previous.y) > 0.08) {
      this.block = {goal: sample.goal_id, x: sample.x, y: sample.y, start: now, last: now,
        stamp: sample.blocked_at, readings: 1};
      return;
    }
    if (sample.blocked_at === previous.stamp) return;
    previous.stamp = sample.blocked_at;
    previous.last = now;
    previous.readings++;
    if (previous.readings < 3 || now - previous.start < 4500 || now < this.quietUntil) return;
    const options = clips.filter(clip => clip.event === "blocked" && clip.file !== this.lastCourtesy);
    const clip = options[0];
    if (clip) {
      this.lastCourtesy = clip.file;
      this.quietUntil = now + 45000;
      this.delay(now);
      return clip;
    }
  }
  delay(now) {
    this.due = now + this.settings.frequency * 1000 * (1 + (Math.random() * 2 - 1) * policy.jitter);
  }
  update(sample, clips, now) {
    if (!this.settings.enabled || !sample?.active || !Number.isFinite(sample.x) || !Number.isFinite(sample.y)) {
      this.reset();
      return;
    }
    if (!this.previous) {
      this.travel = 0;
      this.delay(now);
    } else {
      const step = Math.hypot(sample.x - this.previous.x, sample.y - this.previous.y);
      if (step <= policy.maxStepMeters) this.travel += step;
      else { this.travel = 0; this.delay(now); }
    }
    this.previous = sample;
    const reminder = this.courtesy(sample, clips, now);
    if (reminder) return reminder;
    if (this.block || now < this.due || this.travel < this.settings.distance) return;
    this.delay(now);
    if (Math.random() >= policy.probability) return;
    const clip = this.memory.next(clips, 'patrol', sample.events);
    if (clip) {
      this.travel = 0;
    }
    return clip;
  }
}
