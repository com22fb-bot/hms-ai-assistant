import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { APP_LANGUAGES } from "./i18n/languages.ts";
import {
  AOL_ACCOUNT_SECURITY_URL,
  aolFailureText,
  aolSteps,
  aolText,
} from "./i18n/aolConnect.ts";
import {
  isKnownActiveMailbox,
  mailboxConnectModeFromEmail,
  resolveMailboxProviderFromEmail,
  suggestKnownMailbox,
} from "./mailboxSignup.ts";
import { gateNextAfterResolve } from "./loginGate.ts";

const AOL_DOMAINS = [
  "aol.com",
  "aim.com",
  "verizon.net",
  "netscape.net",
  "netscape.com",
  "cs.com",
  "compuserve.com",
  "aol.co.uk",
  "aol.ca",
];

describe("aol connect copy", () => {
  it("links to the AOL account security page", () => {
    assert.equal(AOL_ACCOUNT_SECURITY_URL, "https://login.aol.com/account/security");
  });

  it("has the guide in all five languages", () => {
    for (const language of APP_LANGUAGES) {
      const steps = aolSteps(language);
      assert.equal(steps.length, 4);
      assert.ok(steps.every((step) => step.length > 10), language);
      assert.match(aolText(language, "step1"), /login\.aol\.com\/account\/security/);
      assert.match(aolText(language, "privacy"), /login\.aol\.com\/account\/security/);
      assert.match(aolText(language, "title"), /AOL/);
      assert.ok(aolText(language, "openAol").length > 10, language);
    }
  });

  it("maps failure codes and keeps unknown codes as fallback", () => {
    assert.match(aolFailureText("es", "wrong_password", "x"), /login\.aol\.com/);
    assert.equal(aolFailureText("en", "unknown_code", "Try again."), "Try again.");
  });
});

describe("aol domain routing", () => {
  it("routes every AOL Mail domain to the AOL app-password form", () => {
    for (const domain of AOL_DOMAINS) {
      const email = `persona@${domain}`;
      assert.equal(resolveMailboxProviderFromEmail(email), "aol", domain);
      assert.equal(mailboxConnectModeFromEmail(email), "aol", domain);
      assert.equal(isKnownActiveMailbox(email), true, domain);
      assert.equal(suggestKnownMailbox(email), null, domain);
    }
    assert.equal(gateNextAfterResolve("signup", false, "aol_imap", "aol"), "aol_connect");
    assert.equal(gateNextAfterResolve("login", true, "aol_imap", "aol"), "aol_connect");
  });

  it("keeps Yahoo domains on Yahoo and rejects foreign domains", () => {
    for (const domain of ["yahoo.com", "yahoo.com.mx", "ymail.com", "rocketmail.com"]) {
      assert.equal(mailboxConnectModeFromEmail(`persona@${domain}`), "yahoo", domain);
    }
    assert.equal(resolveMailboxProviderFromEmail("persona@notaol.com"), "other");
    assert.equal(mailboxConnectModeFromEmail("persona@icloud.com"), "icloud");
  });
});
