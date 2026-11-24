"use strict";
/**
 * The server's time, as this app knows it (D218).
 *
 * A DPoP proof carries the time it was made (`iat`), and the website and the hub refuse one too
 * far from their own clocks. A PC whose clock is minutes out would then be refused on every
 * call, with nothing on the screen to say why. So every answer's `Date` is noted, and proofs are
 * dated by the server's clock: this PC's time plus the offset learned. An offset of more than a
 * day is a broken header, not a clock, and is ignored.
 */

const DAY = 24 * 60 * 60;

class Clock {
  constructor() {
    this.offset = 0;
  }

  /** Learns from an answer's `Date`; returns how far the offset moved, in seconds. */
  note(response) {
    const header = response && response.headers && response.headers.get ? response.headers.get("date") : null;
    const said = Date.parse(header || "");
    if (Number.isNaN(said)) return 0;
    const offset = said / 1000 - Date.now() / 1000;
    if (Math.abs(offset) > DAY) return 0;
    // A Date has whole seconds: within a second of what is known already is the same clock.
    if (Math.abs(offset - this.offset) < 1) return 0;
    const moved = offset - this.offset;
    this.offset = offset;
    return moved;
  }
}

module.exports = { Clock };
