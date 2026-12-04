const supported = new Set(['http:', 'https:']);
const domain = /^(?:[^\s./:@]+\.)+[^\s./:@]+(?::\d+)?(?:[/?#].*)?$/u;

export function validateDestination(input) {
  const value = String(input ?? '').trim();
  if (!/^https?:\/\/[^/?#\s]/i.test(value) || /[\u0000-\u001f\u007f\s\\]/u.test(value)) throw new Error('Enter a complete HTTP or HTTPS URL.');
  let url;
  try { url = new URL(value); } catch { throw new Error('That URL is not valid.'); }
  if (!supported.has(url.protocol) || !url.hostname || url.username || url.password) throw new Error('Use an HTTP(S) URL without embedded credentials.');
  return url.href;
}

const searchUrls = Object.freeze({
  duckduckgo: 'https://duckduckgo.com/?q=',
  html: 'https://html.duckduckgo.com/html/?q=',
  ecosia: 'https://www.ecosia.org/search?q=',
});
export function resolveAddress(input, engine = 'duckduckgo') {
  const value = String(input ?? '').trim();
  if (!value) throw new Error('Enter a website or search query.');
  if (/^https?:/i.test(value)) return validateDestination(value);
  if (value.startsWith('//')) return validateDestination(`https:${value}`);
  if (domain.test(value) && !/\s/u.test(value)) return validateDestination(`https://${value}`);
  if (/^[a-z][a-z\d+.-]*:/i.test(value)) throw new Error('Only HTTP and HTTPS URLs are supported.');
  if (!Object.hasOwn(searchUrls,engine)) throw new Error('Unknown search engine.');
  return searchUrls[engine] + encodeURIComponent(value);
}

export function launchDestination(search) {
  const params = new URLSearchParams(search);
  if (!params.has('url')) return null;
  if (params.getAll('url').length !== 1) throw new Error('Use a single url parameter.');
  return validateDestination(params.get('url'));
}
