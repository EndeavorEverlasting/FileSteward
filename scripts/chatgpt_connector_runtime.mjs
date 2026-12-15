/** Connected GitHub readback for ChatGPT Code Mode. Read-only, no filesystem.
 * Use: captureProvider(tools, {expectedHead, branch}) inside functions.exec.
 * Python verifies the returned source blob bytes separately; neither side
 * self-attests independent review, account authorization, host live proof or merge.
 */
export const REPO = 'EndeavorEverlasting/FileSteward';
export const REQUIRED = Object.freeze([
  'src/filesteward/storage_pressure.py',
  'src/filesteward/pressure_models.py',
  'src/filesteward/platform_atlas.py',
  'scripts/storage_pressure_gate.py',
  'scripts/chatgpt_runtime_entry.py',
  'tests/test_storage_pressure.py',
  'tests/test_pressure_models.py',
  'tests/test_platform_atlas.py',
  'tests/test_chatgpt_runtime_entry.py',
]);
const SHA = /^[0-9a-f]{40}$/;
const API = 'https://api.github.com/repos/' + REPO;

export class ProviderHold extends Error {
  constructor(reason) { super(reason); this.name = 'ProviderHold'; }
}

function decode(response, kind) {
  if (!response?.result || typeof response.result.content !== 'string')
    throw new ProviderHold('MISSING_' + kind + '_RESPONSE');
  try { return JSON.parse(response.result.content); }
  catch { throw new ProviderHold('INVALID_' + kind + '_JSON'); }
}

export async function captureProvider(tools, {branch, expectedHead}) {
  if (typeof branch !== 'string' || !/^[a-zA-Z0-9._\/-]+$/.test(branch) || branch.includes('..') || branch.startsWith('/'))
    throw new ProviderHold('INVALID_BRANCH');
  if (!SHA.test(expectedHead)) throw new ProviderHold('INVALID_EXPECTED_HEAD');
  if (typeof tools?.mcp__GitHub__fetch !== 'function' || typeof tools?.mcp__GitHub__fetch_file !== 'function')
    throw new ProviderHold('CONNECTED_GITHUB_UNAVAILABLE');

  const get = async (suffix, label) => decode(await tools.mcp__GitHub__fetch({url: API + '/' + suffix}), label);
  const ref = await get('git/refs/heads/' + branch, 'REF');
  if (ref.object?.sha !== expectedHead) throw new ProviderHold('HEAD_DRIFT');
  const commit = await get('git/commits/' + expectedHead, 'COMMIT');
  if (commit.sha !== expectedHead || !SHA.test(commit.tree?.sha)) throw new ProviderHold('COMMIT_IDENTITY_OR_TREE_MISMATCH');
  const fullTree = await get('git/trees/' + commit.tree.sha + '?recursive=1', 'TREE');
  if (fullTree.sha !== commit.tree.sha || fullTree.truncated !== false || !Array.isArray(fullTree.tree))
    throw new ProviderHold('INVALID_OR_TRUNCATED_TREE');

  const entries = new Map();
  for (const row of fullTree.tree) {
    if (entries.has(row.path)) throw new ProviderHold('DUPLICATE_TREE_PATH');
    entries.set(row.path, row);
  }
  const files = [];
  const tree = [];
  for (const path of REQUIRED) {
    const row = entries.get(path);
    if (row?.type !== 'blob' || !SHA.test(row.sha)) throw new ProviderHold('REQUIRED_FILE_MISSING');
    const content = await tools.mcp__GitHub__fetch_file({repository_full_name: REPO, path, ref: expectedHead});
    if (content?.result?.sha !== row.sha || typeof content.result.content !== 'string')
      throw new ProviderHold('FILE_BLOB_MISMATCH');
    tree.push({path, type: 'blob', sha: row.sha});
    files.push({path, encoding: 'utf-8', content: content.result.content});
  }
  return {
    schema: 'filesteward.chatgpt-runtime-source-package/v1', repository: REPO,
    candidate_head: expectedHead, tree_sha: commit.tree.sha,
    truncated: false, tree, files,
  };
}
