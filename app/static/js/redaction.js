"use strict";

const EXPORT_IMAGE_FIELD = /^(?:(?:profile|cover|source|maps|static)_)?(?:avatars?|photos?|images?|pictures?|thumbnails?)(?:_?(?:url|uri|src|static))?$/i;
const EXPORT_IMAGE_DATA = /^(?:preview|reverse_search|_avatar_sha256)$/;
const EXPORT_URL = /(?:https?:\/\/|\/\/)[^\s<>"']+|data:image\/[^\s<>"']+/gi;
const EXPORT_EMAIL_AT = "(?:@|\\s*\\[\\s*at\\s*\\]\\s*)";
const EXPORT_EMAIL_DOT = "(?:\\.|\\s*\\[\\s*(?:dot|point)\\s*\\]\\s*)";
const EXPORT_EMAIL = new RegExp(
  "([\\p{L}\\p{N}._%+-]+)" + EXPORT_EMAIL_AT
  + "([\\p{L}\\p{N}-]+)(?:" + EXPORT_EMAIL_DOT + "[\\p{L}\\p{N}-]+)*"
  + EXPORT_EMAIL_DOT + "([\\p{L}]{2,63})(?![\\p{L}\\p{N}-])", "giu",
);
const EXPORT_IPV4 = /(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)/g;
const EXPORT_IPV6 = /(?<![\w:])(?:[\da-f]{0,4}:){2,}(?:\d{1,3}(?:\.\d{1,3}){3}|[\da-f]{0,4})(?![\w:])/gi;
const EXPORT_PHONE = /(?<![\w+])(?:\+|00)?\d(?:[ .()\t\u00a0\u202f-]*\d){6,14}(?![\w])/g;
const EXPORT_USERNAME_FIELD = /^(?:user_?names?|login|handles?|pseudos?|nickname|screen_?name|preferred_?username|acct)$/i;
const EXPORT_NAME_FIELD = /^(?:display_?name|full_?name|real_?name|profile_?name|name|nom)$/i;
const EXPORT_PROFILE_FIELD = /^(?:profile_?(?:url|uri|link)|html_url)$/i;
const EXPORT_PHONE_FIELD = /^(?:telephone|phone(?:_?(?:number|national))?|mobile(?:_?number)?|tel)$/i;

const maskPhone = (value) => "***" + String(value).replace(/\D/g, "").slice(-2);
const escapePattern = (value) => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const imageField = (key) => EXPORT_IMAGE_FIELD.test(key.replace(/([a-z])([A-Z])/g, "$1_$2"))
  || EXPORT_IMAGE_DATA.test(key);

function decodeExportUrl(text) {
  for (let i = 0; i < 2; i++) {
    try { text = decodeURIComponent(text); } catch { break; }
  }
  return text;
}

function redactExport(payload, { redactKeys = true } = {}) {
  const names = new Set([payload.meta?.analyst, payload.meta?.client].filter(Boolean));
  const usernames = new Set();
  const profiles = new Set();
  const phones = new Set();
  const images = new Set();
  const collectImages = (value) => {
    if (typeof value === "string" && /^(?:https?:\/\/|\/\/|data:image\/)/i.test(value)) {
      images.add(decodeExportUrl(value).replace(/^https?:/i, ""));
    } else if (value && typeof value === "object") {
      Object.values(value).forEach(collectImages);
    }
  };
  const collect = (value, key = "") => {
    if (imageField(key)) collectImages(value);
    if (typeof value === "string" && value.trim()) {
      if (EXPORT_USERNAME_FIELD.test(key)) usernames.add(value.trim().replace(/^@/, ""));
      if (EXPORT_NAME_FIELD.test(key)) names.add(value.trim());
      if (EXPORT_PROFILE_FIELD.test(key)) profiles.add(decodeExportUrl(value));
    }
    if (!value || typeof value !== "object") return;
    if (Array.isArray(value)) {
      value.forEach((v) => collect(v, key));
      return;
    }
    if (value.category === "account" && typeof value.url === "string") profiles.add(decodeExportUrl(value.url));
    if (value.type === "username" && typeof value.value === "string") usernames.add(value.value.replace(/^@/, ""));
    if (value.type === "name" && typeof value.value === "string") names.add(value.value);
    if (value.type === "image") collectImages([value.value, value.raw]);
    if (value.type === "phone") {
      for (const phone of [value.value, value.raw, value.phone_national].filter(Boolean)) {
        phones.add(phone.replace(/\D/g, ""));
      }
    }
    Object.entries(value).forEach(([k, v]) => collect(v, k));
  };
  collect(payload);
  const imageUrls = [...images];
  const patterns = (values, boundary) => [...values].filter(Boolean).sort((a, b) => b.length - a.length)
    .map((value) => new RegExp(`(?<![${boundary}])${value.trim().split(/\s+/).map(escapePattern).join("\\s+")}(?![${boundary}])`, "giu"));
  const namePatterns = patterns(names, "\\p{L}\\p{N}");
  const usernamePatterns = patterns(usernames, "\\p{L}\\p{N}_");

  const maskText = (text) => {
    text = text.replace(EXPORT_EMAIL, (_, local, domain, tld) => local[0] + "***@" + domain[0] + "***." + tld);
    text = text.replace(EXPORT_IPV6, (ip) => {
      try { new URL(`http://[${ip}]`); } catch { return ip; }
      return ip.endsWith("::") ? ip + "*" : ip.slice(0, ip.lastIndexOf(":") + 1) + "*";
    });
    text = text.replace(EXPORT_IPV4, (ip) => ip.split(".").every((octet) => Number(octet) <= 255)
      ? ip.slice(0, ip.lastIndexOf(".") + 1) + "*" : ip);
    text = text.replace(EXPORT_PHONE, (phone) => {
      const digits = phone.replace(/\D/g, "");
      const international = /^(?:\+|00)/.test(phone) && digits.length >= 9;
      const national = digits.length === 10;
      return international || national || phones.has(digits) ? maskPhone(phone) : phone;
    });
    for (const pattern of namePatterns) text = text.replace(pattern, "[Nom masqué]");
    for (const pattern of usernamePatterns) text = text.replace(pattern, "[Pseudo masqué]");
    return text;
  };
  const redactText = (text) => {
    // Traiter les URL séparément pour conserver les liens publics qui ne contiennent pas de donnée masquée.
    let output = "", end = 0;
    for (const match of text.matchAll(EXPORT_URL)) {
      const url = match[0];
      const decoded = decodeExportUrl(url);
      const media = /^data:image\/|\.(?:png|jpe?g|gif|webp|svg|avif|bmp|heic|tiff?)(?=\b|$)/i.test(decoded)
        || imageUrls.some((image) => decoded.includes(image));
      output += maskText(text.slice(end, match.index));
      const form = decoded.replace(/\+/g, " ");
      if (!media) {
        const profile = [...profiles].some((link) => decoded === link || decoded.startsWith(link + "?")
          || decoded.startsWith(link + "/") || decoded.startsWith(link + "#"));
        output += profile || maskText(decoded) !== decoded || maskText(form) !== form ? "[Lien expurgé]" : url;
      }
      end = match.index + url.length;
    }
    return output + maskText(text.slice(end));
  };
  const redact = (value, key = "") => {
    if (Array.isArray(value)) return value.map((entry) => redact(entry, key)).filter((entry) => entry !== "");
    if (value && typeof value === "object") {
      return Object.fromEntries(Object.entries(value).filter(([k]) => !imageField(k)).map(([k, v]) => {
        if (value.type === "image" && ["value", "raw"].includes(k)) return [k, "[Image masquée]"];
        if (value.type === "phone" && ["value", "raw"].includes(k) && v) return [k, maskPhone(v)];
        return [redactKeys ? redactText(k) : k, redact(v, k)];
      }));
    }
    if (value != null && EXPORT_PHONE_FIELD.test(key) && /\d/.test(value)) return maskPhone(value);
    if (typeof value === "string") return redactText(value);
    return value;
  };
  return redact(payload);
}
