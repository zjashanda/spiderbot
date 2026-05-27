const fs = require('fs');
const path = require('path');
const puppeteer = require(path.join(process.env.TEMP || process.env.TMP || '.', 'codex-puppeteer-core', 'node_modules', 'puppeteer-core'));

const projectName = process.argv[2] || process.env.ixunfproject || '核心研发平台语音群';
const chromePath = process.env.CHROME_PATH || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const outDir = path.resolve(process.cwd(), 'result', `iflytek_project_discovery_${new Date().toISOString().replace(/[-:TZ.]/g, '').slice(0, 14)}`);

function requireEnv(name) {
  if (!process.env[name]) throw new Error(`请先设置环境变量 ${name}`);
  return process.env[name];
}

async function waitIdle(page) {
  await page.waitForNetworkIdle({ idleTime: 1200, timeout: 15000 }).catch(() => {});
}

async function login(page) {
  await page.goto('https://sso.iflytek.com:8443/sso/login?service=https://one.iflytek.com/login/?c_url=https://one.iflytek.com/cloud-work/cyxt/dashboard', { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForSelector('#username', { timeout: 30000 });
  await page.type('#username', requireEnv('ixunfuser'));
  await page.type('#password', requireEnv('ixunfpwd'));
  await Promise.all([
    page.waitForNavigation({ waitUntil: 'domcontentloaded', timeout: 60000 }).catch(() => {}),
    page.click("input[type='submit']"),
  ]);
  await waitIdle(page);
}

async function fetchJson(page, url) {
  return page.evaluate(async (url) => (await fetch(url)).json(), url);
}

function buildTree(items) {
  const byParent = new Map();
  for (const item of items || []) {
    const parentId = item.parentId || 0;
    if (!byParent.has(parentId)) byParent.set(parentId, []);
    byParent.get(parentId).push(item);
  }
  for (const list of byParent.values()) list.sort((a, b) => (a.sort || 0) - (b.sort || 0) || (a.id || 0) - (b.id || 0));
  const walk = (parentId = 0, parents = []) => (byParent.get(parentId) || []).map((item) => ({
    id: item.id,
    name: item.menuName,
    path: [...parents, item.menuName].filter(Boolean).join(' / '),
    url: item.menuUrlNew || item.menuUrl || '',
    relationTag: item.relationTag || '',
    type: item.type || '',
    link: item.isLink || '',
    children: walk(item.id, [...parents, item.menuName]),
  }));
  return walk();
}

async function main() {
  fs.mkdirSync(outDir, { recursive: true });
  const browser = await puppeteer.launch({
    executablePath: chromePath,
    headless: 'new',
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--ignore-certificate-errors'],
  });
  const page = await browser.newPage();
  try {
    await login(page);
    const projects = await fetchJson(page, '/cyxt/collab/api/base/project/getAccessProjects');
    const project = (projects.info || []).find((item) => item.projectName === projectName);
    if (!project) throw new Error(`未找到项目：${projectName}`);
    const projectId = Number(project.projectId);
    const changed = await fetchJson(page, `/cyxt/collab/api/base/project/changeProjectBule?projectId=${projectId}`);
    const info = changed.info || {};
    const output = {
      discoveredAt: new Date().toISOString(),
      project,
      projectId,
      privileges: (info.privileges || []).map((p) => ({ code: p.privilegeCode, name: p.privilegeName })),
      menus: buildTree(info.menus || []),
      panshiMenus: buildTree(info.panshiMenus || []),
    };
    const outPath = path.join(outDir, 'project_discovery.json');
    fs.writeFileSync(outPath, JSON.stringify(output, null, 2), 'utf8');
    console.log(JSON.stringify({ outDir, outPath, projectId, projectName: project.projectName }, null, 2));
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
