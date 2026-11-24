"use strict";
/**
 * The sign-in this app holds: tokens from the website, bound to this installation's key.
 *
 * An access token lives minutes; it is refreshed a minute before it runs out, or when the hub
 * says it is no longer good. The website rotates refresh tokens -- a refresh token is spent once,
 * and spending one twice ends the sign-in -- so only one refresh is ever in flight: every
 * caller waits for the same one.
 */

class SignedOut extends Error {
  constructor(message = "Sign in again.") {
    super(message);
    this.code = "SIGNED_OUT";
  }
}

const EARLY_MS = 60 * 1000;

class Session {
  constructor({ gateway, saved = null, onChange = async () => {}, now = () => Date.now() }) {
    this.gateway = gateway;
    this.tokens = saved && saved.refresh_token ? saved : null;
    this.onChange = onChange;
    this.now = now;
    this.refreshing = null;
  }

  get signedIn() {
    return Boolean(this.tokens);
  }

  get member() {
    return this.tokens ? this.tokens.member || null : null;
  }

  /** Keeps what the website answered: a sign-in, or a refresh. */
  async adopt(answer) {
    if (!answer || typeof answer.access_token !== "string" || typeof answer.refresh_token !== "string") {
      throw new SignedOut("The website's answer was not a sign-in. Sign in again.");
    }
    const lifetime = Math.max(Number(answer.expires_in) || 0, 0) * 1000;
    this.tokens = {
      access_token: answer.access_token,
      refresh_token: answer.refresh_token,
      expires_at: this.now() + lifetime,
      member: answer.member || (this.tokens && this.tokens.member) || null,
    };
    await this.onChange(this.tokens);
    return this.tokens;
  }

  /** An access token: the one held while it has more than a minute left, else a new one. */
  async accessToken({ fresh = false } = {}) {
    if (!this.tokens) throw new SignedOut();
    if (!fresh && this.tokens.expires_at - this.now() > EARLY_MS) return this.tokens.access_token;
    if (!this.refreshing) {
      const spending = this.tokens.refresh_token;
      this.refreshing = (async () => {
        try {
          await this.adopt(await this.gateway.refresh(spending));
        } catch (error) {
          if (error instanceof SignedOut || error.status === 401 || error.status === 403) {
            await this.forget();
            throw new SignedOut();
          }
          throw error;
        } finally {
          this.refreshing = null;
        }
      })();
    }
    await this.refreshing;
    if (!this.tokens) throw new SignedOut();
    return this.tokens.access_token;
  }

  async forget() {
    this.tokens = null;
    await this.onChange(null);
  }
}

module.exports = { Session, SignedOut };
