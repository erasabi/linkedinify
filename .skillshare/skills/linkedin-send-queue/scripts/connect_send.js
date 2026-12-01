(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const name = (document.title || "").replace(/\s*\|\s*LinkedIn.*$/, "").trim();
  const slug = location.pathname.split("/").filter(Boolean).pop() || "";
  const first = (name.split(/\s+/)[0] || "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const limitRe = /weekly invitation limit|can.?t send invitations|cannot send invitations|invitation limit|you.?ve reached the|try again later/i;

  const findBtn = (root, re) => {
    if (!root || !root.querySelectorAll) return null;
    for (const btn of root.querySelectorAll("button")) {
      if (re.test(`${btn.innerText || ""} ${btn.getAttribute("aria-label") || ""}`)) return btn;
    }
    for (const el of root.querySelectorAll("*")) {
      if (el.shadowRoot) {
        const hit = findBtn(el.shadowRoot, re);
        if (hit) return hit;
      }
    }
    return null;
  };

  const waitFor = async (fn, tries, gap) => {
    for (let i = 0; i < tries; i++) {
      if (fn()) return true;
      await sleep(gap);
    }
    return fn();
  };

  // Robust "invite sent" detector. Does NOT depend on the profile's first name,
  // because LinkedIn labels it inconsistently (full name, nickname, initial).
  // Any of these means the invite is outstanding:
  //   1. aria-label like "Pending, click to withdraw invitation sent to ..."
  //   2. a button/anchor whose visible text is exactly "Pending"
  //   3. aria-label containing both "pending" and "withdraw"
  const isPending = () => {
    for (const el of document.querySelectorAll("a,button")) {
      const label = (el.getAttribute("aria-label") || "").toLowerCase();
      if (/pending/.test(label) && /(withdraw|invitation)/.test(label)) return true;
      const txt = (el.innerText || "").trim();
      if (/^pending$/i.test(txt) && el.getBoundingClientRect().height > 8) return true;
    }
    return false;
  };

  const dialogInfo = () => {
    const send = findBtn(document, /send without a note/i);
    if (!send) return null;
    let host = send;
    let text = "";
    for (let i = 0; i < 12 && host; i++) {
      const t = (host.innerText || "").trim();
      if (t.length > 40 && t.length < 900) {
        text = t;
        break;
      }
      host = host.parentElement || host.getRootNode()?.host;
    }
    return {
      send,
      disabled: !!send.disabled,
      email: /email address/i.test(text),
      limit: limitRe.test(text),
    };
  };

  if (/login|authwall|checkpoint|signup/i.test(location.pathname)) return { status: "login", name };
  if (limitRe.test(document.body.innerText || "")) return { status: "limit", name };
  if (isPending()) return { status: "pending", name };

  const direct = [...document.querySelectorAll("a")].find((a) => {
    const href = a.getAttribute("href") || "";
    const label = a.getAttribute("aria-label") || "";
    return href.includes(slug) && /^Invite .+ to connect$/i.test(label);
  });

  if (direct) {
    direct.click();
  } else {
    const more = [...document.querySelectorAll("button")].find((el) => {
      const r = el.getBoundingClientRect();
      // Looser vertical band so sticky headers / zoom / short cards still match.
      return (el.innerText || "").trim() === "More" && r.height > 15 && r.top > 120 && r.top < 1000;
    });
    if (!more) return { status: "no_connect", name };
    more.click();
    await sleep(700);
    const shown = (label) =>
      [...document.querySelectorAll("div,a,span,button")].some(
        (el) => (el.innerText || "").trim() === label && el.getBoundingClientRect().height > 10
      );
    if (shown("Remove connection")) return { status: "already_connected", name };
    const connect = [...document.querySelectorAll("a")].find(
      (a) =>
        (a.innerText || "").trim() === "Connect" &&
        (a.getAttribute("href") || "").includes(slug) &&
        a.getBoundingClientRect().height > 10
    );
    if (!connect) return { status: "no_connect", name };
    connect.click();
  }

  // Wait for the invitation dialog to actually render (LinkedIn is a slow SPA).
  await waitFor(() => !!dialogInfo(), 6, 500);
  const info = dialogInfo();
  if (!info) {
    // No modal appeared. Maybe the invite was fired anyway (direct invite links
    // sometimes submit without a dialog). Verify before calling it a miss.
    const sent = await waitFor(isPending, 8, 800);
    return { status: sent ? "pending" : "no_modal", name };
  }
  if (info.limit) return { status: "limit", name };
  if (info.disabled || info.email) {
    const dismiss = findBtn(document, /dismiss/i);
    if (dismiss) dismiss.click();
    return { status: "email_required", name };
  }
  info.send.click();
  // Poll up to ~8s for the Pending indicator instead of a single 1.5s check.
  const sent = await waitFor(isPending, 10, 800);
  return { status: sent ? "pending" : "no_modal", name };
})()
