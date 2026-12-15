import test from 'node:test';
import assert from 'node:assert/strict';
import {REPO, REQUIRED, ProviderHold, captureProvider} from '../chatgpt_connector_runtime.mjs';

const HEAD = 'a'.repeat(40), TREE = 'b'.repeat(40);
function connector({refHead = HEAD, truncated = false, badFile = false} = {}) {
  const rows = REQUIRED.map((path, index) => ({path, type: 'blob', sha: String(index).padStart(40, '0')}));
  const fetch = async ({url}) => {
    let payload;
    if (url.includes('/git/refs/')) payload = {object: {sha: refHead}};
    else if (url.includes('/git/commits/')) payload = {sha: HEAD, tree: {sha: TREE}};
    else if (url.includes('/git/trees/')) payload = {sha: TREE, truncated, tree: rows};
    else throw new Error('unexpected endpoint');
    return {result: {content: JSON.stringify(payload)}};
  };
  return {
    mcp__GitHub__fetch: fetch,
    mcp__GitHub__fetch_file: async ({repository_full_name, path, ref}) => {
      assert.equal(repository_full_name, REPO); assert.equal(ref, HEAD);
      const row = rows.find(x => x.path === path);
      return {result: {sha: badFile ? 'e'.repeat(40) : row.sha, content: 'synthetic'}};
    },
  };
}

test('builds a complete exact-head read-only package', async () => {
  const result = await captureProvider(connector(), {branch:'feature/test',expectedHead:HEAD});
  assert.equal(result.candidate_head, HEAD);
  assert.equal(result.tree_sha, TREE);
  assert.equal(result.files.length, REQUIRED.length);
  assert.deepEqual(result.tree.map(x => x.path), REQUIRED);
  assert.equal(result.files[0].encoding, 'utf-8');
});

test('rejects original-provider drift and source mismatch', async () => {
  const run = (tool) => captureProvider(tool,{branch:'feature/test',expectedHead:HEAD});
  await assert.rejects(run(connector({refHead:'f'.repeat(40)})), /HEAD_DRIFT/);
  await assert.rejects(run(connector({truncated:true})), /INVALID_OR_TRUNCATED_TREE/);
  await assert.rejects(run(connector({badFile:true})), /FILE_BLOB_MISMATCH/);
});

test('rejects missing connected tools and invalid refs before provider access', async () => {
  await assert.rejects(captureProvider({}, {branch:'feature/test',expectedHead:HEAD}), /CONNECTED_GITHUB_UNAVAILABLE/);
  await assert.rejects(captureProvider({}, {branch:'../escape',expectedHead:HEAD}), /INVALID_BRANCH/);
  await assert.rejects(captureProvider({}, {branch:'feature/test',expectedHead:'a'}), /INVALID_EXPECTED_HEAD/);
  assert.equal(ProviderHold.name, 'ProviderHold');
});
