// Turns WPS's shorthand Yoshimura names (e.g. "EXHAUST RACE AT2 FULL SYSTEM SS/SS/CF YAM")
// into Yoshimura's own naming style ("Race AT2 Stainless Full Exhaust, w/ Stainless Muffler & Carbon Fiber End Cap").
// Returns "" when it can't decode a name, so the page falls back to the normal title.
(function () {
  const MAT = { SS: "Stainless", TI: "Titanium", CF: "Carbon Fiber", AL: "Aluminum" };
  const MAKES = /\b(YAM|YAMAHA|HON|HONDA|KAW|KAWASAKI|SUZ|SUZUKI|KTM\/HUS|HUS\/KTM|KTM|HUS|TRI|BMW|APR|BEN|CF ?MOTO|CFMOTO)\b/g;
  const tc = s => s.toLowerCase().replace(/\b([a-z])/g, m => m.toUpperCase());

  function model(U) {
    const m = U.match(/\b(RS-?12 ?EVO|RS-?12 ?ADV|ADV [A-Z]* ?RS-?12|RS-?12|RS-?9T|RS-?9|RS-?4T|RS-?4|RS-?5|RS-?3|RS-?2|AT2|ALPHA[- ]T|ALPHA|R-?77D|R-?77|TRC|TRS)\b/);
    if (!m) return "";
    let t = m[1];
    if (/ADV/.test(t)) return "RS-12 ADV";
    if (/EVO/.test(t)) return "RS-12evo";
    if (/^ALPHA[- ]T$/.test(t)) return "Alpha T";
    if (t === "ALPHA") return "Alpha";
    return t.replace(/^RS-?(\d+T?)$/, "RS-$1").replace(/^R-?77(D?)$/, "R-77$1");
  }

  function exhaust(it, U) {
    const mdl = model(U);
    if (!mdl) return "";
    const line = /\bSIGNATURE\b/.test(U) ? "Signature Series" : /\bRACE\b/.test(U) ? "Race" : /\bSTREET\b/.test(U) ? "Street" : /\bENDURO\b/.test(U) ? "Enduro" : "";
    let type;
    if (/\b(3\/4|3QTR)\b/.test(U)) type = "3/4 Exhaust";
    else if (/\b(SLIP-ON|SLIP ON|SO|BOLT-ON)\b/.test(U)) type = "Slip-On Exhaust";
    else if (/\b(FS|FULL-SYS|FULL SYS|FULL SYSTEM|SYSTEM)\b/.test(U)) type = "Full Exhaust";
    else if (/SLIP/i.test(it.p || "")) type = "Slip-On Exhaust";
    else if (/FULL|SYSTEM/i.test(it.p || "")) type = "Full Exhaust";
    else return "";
    if (/\bDUAL\b/.test(U)) type = "Dual " + type;
    const mm = U.match(/\b(SS|TI|CF|AL)(?:[-\/](SS|TI|CF|AL))(?:[-\/](SS|TI|CF|AL))?\b/);
    const head = mm ? MAT[mm[1]] : (/\bTI\b/.test(U) ? "Titanium" : "");
    let t = [line, mdl, head, type].filter(Boolean).join(" ");
    if (mm) {
      const extras = [];
      if (mm[2]) extras.push(MAT[mm[2]] + " Muffler");
      if (mm[3]) extras.push(MAT[mm[3]] + " End Cap");
      if (extras.length) t += ", w/ " + extras.join(" & ");
    }
    if (/\bW\/ ?S\/?A\b/.test(U)) t += (mm ? " & " : ", w/ ") + "Spark Arrestor";
    return t;
  }

  function fender(U) {
    if (!/^(FE |FENDER ELIMINATOR)/.test(U)) return "";
    const v2 = /\bV2\b/.test(U);
    let t = "Fender Eliminator " + (v2 ? "V2 " : "") + "Kit";
    if (/OEM TURN SIGNAL BRACKET/.test(U)) return "Fender Eliminator V2, OEM Turn Signal Bracket";
    const k = U.match(/LED TURN SIG KIT (?:TYPE )?([A-Z])\b/);
    if (k) t += ", w/ Standard LED Turn Signals (Type " + k[1] + ")";
    return t;
  }

  window.yoshiTitle = function (it) {
    if (!it || it.b !== "YOSHIMURA") return "";
    const U = String(it.n || "").toUpperCase().replace(/\s+/g, " ").trim();
    if (/^WASH PLUG/.test(U)) return "Wash Plug";
    const f = fender(U); if (f) return f;
    const exhaustish = /\b(EXHAUST|SLIP-ON|SLIP ON|SO|FS|FULL-SYS|FULL SYS|SYSTEM|BOLT-ON|3\/4|3QTR)\b/.test(U) || /^(AT2|R-77|RS-?\d)/.test(U);
    const notWhole = /\b(SPARK|ARRESTOR|INSERT|REPACK|DECAL|BRACKET|END CAP KIT|END CAP COVER|HEAT SHIELD|PLATE FRAME)\b/.test(U);
    if (exhaustish && !notWhole) { const e = exhaust(it, U); if (e) return e; }
    // Parts and accessories: spell out WPS's full description (its short product names are sometimes wrong).
    if (/HEAT SHIELD|PLATE FRAME/.test(U)) return String(it.p || "").trim() || tc(U);
    let t = U.replace(MAKES, " ")
      .replace(/\b(REPLACEMENT PART|REPLACEMENT)\b/g, " ")
      .replace(/\bRS(\d+T?)\b/g, "RS-$1")
      .replace(/\b(\d+(?:\.\d+)?)"?\s*IN\b/g, '$1"').replace(/\b(\d+\.\d+)\b(?!")/g, '$1"')
      .replace(/\b(\d+)\/PCS\b/, "($1 pcs)").replace(/\bW\/S\/?A\b/g, "w/ Spark Arrestor")
      .replace(/\s+/g, " ").trim();
    t = tc(t).replace(/\bRs-/g, "RS-").replace(/\b(Rs-\d+)t\b/gi, m => m.toUpperCase()).replace(/\bW\/ /g, "w/ ").replace(/\b(Gsxr|Gsxs|Ds)(\S*)/gi, m => m.toUpperCase()).replace(/\bYm(\d)/, "YM$1").replace(/\bCf\b/, "Carbon Fiber").replace(/\bPcs\b/, "pcs");
    return t;
  };
})();
