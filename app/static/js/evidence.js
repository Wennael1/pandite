"use strict";
// Preuve et dossier : relecture des résultats (validé / faux positif, motif, note), notes du dossier.
// Tout est gardé sur le serveur, par session (app/evidence_routes.py), et effacé avec « Effacer mes données ».

// ---------- relecture d'un résultat ----------
let reviewing = null;
function openReview(r) {
  reviewing = r;
  const rv = reviewOf(r) || {};
  $("#review-target").textContent = [r.platform, r.url].filter(Boolean).join(" · ");
  for (const x of document.querySelectorAll('input[name="review-verdict"]')) x.checked = x.value === (rv.verdict || "");
  $("#review-reason").value = rv.reason || "";
  $("#review-note").value = rv.note || "";
  $("#review-error").hidden = true;
  $("#review-dialog").showModal();
}

async function saveReview() {
  const r = reviewing, key = r && resultKey(r);
  if (!key) return;
  const verdict = document.querySelector('input[name="review-verdict"]:checked')?.value || null;
  const body = { key, verdict, reason: $("#review-reason").value.trim(), note: $("#review-note").value.trim() };
  const err = $("#review-error");
  if (verdict && !body.reason) {
    err.textContent = "Indiquez le motif de la décision : ce qui la fonde.";
    err.hidden = false;
    $("#review-reason").focus();
    return;
  }
  try {
    const res = await fetch("/api/reviews", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(typeof d.detail === "string" ? d.detail : d.detail?.[0]?.msg || `erreur ${res.status}`);
    if (d.review) reviews.set(key, d.review); else reviews.delete(key);
  } catch (e) {
    err.textContent = `Relecture non enregistrée : ${e.message}`;
    err.hidden = false;
    return;
  }
  $("#review-dialog").close();
  render();
}

// ---------- dossier : notes (et fiche de cadrage) ----------
const dossier = { notes: "", framing: {}, expired: false };
async function loadDossier() {
  try {
    const r = await fetch("/api/dossier");
    if (r.ok) Object.assign(dossier, await r.json());
  } catch {}
}
async function saveDossier() {
  const body = { notes: dossier.notes, framing: dossier.framing };
  try {
    const r = await fetch("/api/dossier", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      throw new Error(d.detail?.[0]?.msg || `erreur ${r.status}`);
    }
    return true;
  } catch (e) {
    const note = $("#report-note");
    note.textContent = `Dossier non enregistré sur le serveur : ${e.message}`;
    note.hidden = false;
    return false;
  }
}
// « Nouvelle analyse » : notes, cadrage et relectures du dossier sont effacés sur le serveur
async function resetDossier() {
  reviews.clear();
  Object.assign(dossier, { notes: "", framing: {}, expired: false });
  try { await fetch("/api/dossier", { method: "DELETE" }); } catch {}
}

// relectures des résultats d'un ensemble (exports) : clé -> relecture
function reviewsFor(results) {
  const out = {};
  for (const r of results) {
    const k = resultKey(r);
    if (k && reviews.has(k)) out[k] = reviews.get(k);
  }
  return out;
}
