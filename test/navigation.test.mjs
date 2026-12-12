import { test } from 'node:test';
import assert from 'node:assert/strict';
import { launchDestination, resolveAddress, validateDestination } from '../public/navigation.js';

const cases = [
  ['https://wasmarcade.com/', 'https://wasmarcade.com/'],
  ['http://example.com/a?x=1#y', 'http://example.com/a?x=1#y'],
  ['example.com/path?a=1', 'https://example.com/path?a=1'],
  ['example.com:443/path', 'https://example.com/path'],
  ['//example.com/path', 'https://example.com/path'],
  ['aerospace engineering', 'https://www.startpage.com/sp/search?query=aerospace%20engineering'],
  ['café & tea', 'https://www.startpage.com/sp/search?query=caf%C3%A9%20%26%20tea'],
  ['   hello   ', 'https://www.startpage.com/sp/search?query=hello'],
];
for (const [input, expected] of cases) test(`address: ${input}`, () => assert.equal(resolveAddress(input), expected));
for (const input of ['', 'javascript:alert(1)', 'data:text/html,test', 'file:///etc/passwd', 'ftp://example.com', 'http://', 'https://u:p@example.com/', 'https://example.com\\evil', 'https:///example.com', 'https://example.com/\nfoo']) test(`reject: ${JSON.stringify(input)}`, () => assert.throws(() => resolveAddress(input)));

test('launch parameter preserves query, hash, and percent encoding', () => {
  const url = 'https://example.com/?q=%2520&test=yes#abc';
  assert.equal(launchDestination(`?url=${encodeURIComponent(url)}`), url);
});
test('launch accepts HTTP', () => assert.equal(launchDestination('?url=http%3A%2F%2Fexample.com'), 'http://example.com/'));
test('launch absent', () => assert.equal(launchDestination('?other=x'), null));
for (const search of ['?url=', '?url=example.com', '?url=javascript%3Aalert(1)', '?url=https%3A%2F%2Fexample.com&url=https%3A%2F%2Fother.com', '?url=%ZZ']) test(`reject launch ${search}`, () => assert.throws(() => launchDestination(search)));
test('strict launch does not search', () => assert.throws(() => validateDestination('search term')));

test('search engine selection preserves query encoding and URLs',()=>{
  assert.equal(resolveAddress('café & tea','startpage'),'https://www.startpage.com/sp/search?query=caf%C3%A9%20%26%20tea');
  assert.equal(resolveAddress('aerospace engineering','ecosia'),'https://www.ecosia.org/search?q=aerospace%20engineering');
  assert.equal(resolveAddress('https://example.com/','startpage'),'https://example.com/');
  assert.throws(()=>resolveAddress('search','__proto__'));
  assert.throws(()=>resolveAddress('search','duckduckgo'));
  assert.throws(()=>resolveAddress('search','html'));
});
