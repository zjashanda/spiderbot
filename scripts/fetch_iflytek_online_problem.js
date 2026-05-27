const fs = require('fs');
const path = require('path');
const puppeteer = require(path.join(process.env.TEMP || process.env.TMP || '.', 'codex-puppeteer-core', 'node_modules', 'puppeteer-core'));

function arg(name, fallback = '') {
  const eqPrefix = `--${name}=`;
  const eqItem = process.argv.find((x) => x.startsWith(eqPrefix));
  if (eqItem) return eqItem.slice(eqPrefix.length);
  const idx = process.argv.indexOf(`--${name}`);
  return idx >= 0 && process.argv[idx + 1] ? process.argv[idx + 1] : fallback;
}

function safeName(value) {
  return String(value || 'all').replace(/[^\w.-]+/g, '_');
}

const creatorArg = arg('creator', process.env.CREATOR || '');
const creatorsArg = arg('creators', process.env.CREATORS || creatorArg);
const creators = creatorsArg.split(',').map((x) => x.trim()).filter(Boolean);
const filterKey = arg('filter-key', process.env.FILTER_KEY || 'creator');
const projectName = arg('project', process.env.ixunfproject || '核心研发平台语音群');
const chromePath = process.env.CHROME_PATH || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const stamp = new Date().toISOString().replace(/[-:TZ.]/g, '').slice(0, 14);
const creatorLabel = creators.length ? creators.map(safeName).join('_') : 'all';
const outDir = path.resolve(process.cwd(), 'result', `online_problem_${filterKey}_${creatorLabel}_${stamp}`);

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

async function fetchJson(page, url, body = null) {
  return page.evaluate(async ({ url, body }) => {
    const response = await fetch(url, body ? {
      method: 'POST',
      headers: { 'content-type': 'application/json;charset=UTF-8' },
      body: JSON.stringify(body),
    } : undefined);
    return response.json();
  }, { url, body });
}

function valueToDisplay(value) {
  if (value == null) return '';
  if (Array.isArray(value)) return value.map(valueToDisplay).filter(Boolean).join('; ');
  if (typeof value === 'object') {
    if (Object.prototype.hasOwnProperty.call(value, 'val')) return valueToDisplay(value.val);
    if (Object.prototype.hasOwnProperty.call(value, 'name')) return valueToDisplay(value.name);
    if (Object.prototype.hasOwnProperty.call(value, 'label')) return valueToDisplay(value.label);
    return JSON.stringify(value);
  }
  return String(value);
}

function valueToKey(value) {
  if (value == null) return '';
  if (Array.isArray(value)) return value.map(valueToKey).filter(Boolean).join('; ');
  if (typeof value === 'object') {
    if (Object.prototype.hasOwnProperty.call(value, 'key')) return valueToKey(value.key);
    if (Object.prototype.hasOwnProperty.call(value, 'account')) return valueToKey(value.account);
    return '';
  }
  return String(value);
}

function flattenItem(item, creatorValue) {
  const row = {
    '筛选创建人': creatorValue,
    '__id': item.id,
    '__productId': item.productId,
    '__url': item.url || '',
  };
  for (const detail of item.detailList || []) {
    const name = detail.name || detail.key;
    const display = valueToDisplay(detail.val);
    const key = valueToKey(detail.val);
    row[name] = display;
    if (key && key !== display) row[`${name}__key`] = key;
  }
  return row;
}

async function findProject(page) {
  const projects = await fetchJson(page, '/cyxt/collab/api/base/project/getAccessProjects');
  const project = (projects.info || []).find((item) => item.projectName === projectName);
  if (!project) throw new Error(`未找到项目：${projectName}`);
  const projectId = Number(project.projectId);
  await fetchJson(page, `/cyxt/collab/api/base/project/changeProjectBule?projectId=${projectId}`);
  return { project, projectId };
}

async function fetchOneCreator(page, projectId, fields, fieldKeyList, creatorValue) {
  const filterField = fields.find((field) => field.fieldKey === filterKey);
  const pageSearchFieldList = [
    { fieldKey: 'title', fieldValue: '', fieldOperator: 'like', fieldCategory: '1', fieldType: '1' },
    {
      fieldKey: filterKey,
      fieldValue: [creatorValue],
      fieldOperator: (filterField && filterField.fieldOperator) || 'in',
      fieldType: (filterField && filterField.fieldType) || '5',
    },
  ];
  const limit = 100;
  const pages = [];
  let total = null;
  for (let start = 0; total == null || start < total; start += limit) {
    const body = {
      pageSearchFieldList,
      productId: projectId,
      desc: true,
      fieldKeyList,
      limit,
      orderBy: 'createAt',
      start,
    };
    const data = await fetchJson(page, `/cyxt/api/panshi/psOnlineproblem/page?productId=${projectId}`, body);
    if (data.code !== 'E00000000') throw new Error(`接口返回异常：${data.code || ''} ${data.msg || ''}`);
    const info = data.info || {};
    if (total == null) total = Number(info.total || 0);
    pages.push({ start, body, response: data });
    if (!info.data || info.data.length === 0) break;
  }
  const rawItems = pages.flatMap((entry) => (entry.response.info && entry.response.info.data) || []);
  const rows = rawItems.map((item) => flattenItem(item, creatorValue));
  return { creator: creatorValue, total, fetchedRows: rows.length, pages, rows };
}

async function main() {
  if (!creators.length) throw new Error('请通过 --creator=<账号>、--creators=<账号1,账号2> 或 CREATORS 设置筛选账号');
  fs.mkdirSync(outDir, { recursive: true });
  const browser = await puppeteer.launch({
    executablePath: chromePath,
    headless: 'new',
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--ignore-certificate-errors'],
  });
  const page = await browser.newPage();
  try {
    await login(page);
    const { project, projectId } = await findProject(page);
    const fieldResponse = await fetchJson(page, `/cyxt/api/panshi/psOnlineproblem/list/field?productId=${projectId}&isProcess=1`);
    const fields = Array.isArray(fieldResponse.info) ? fieldResponse.info : [];
    const fieldKeyList = [...new Set(fields.map((field) => field.fieldKey).filter(Boolean))];

    const results = [];
    const combinedRows = [];
    for (const creatorValue of creators) {
      const result = await fetchOneCreator(page, projectId, fields, fieldKeyList, creatorValue);
      const creatorDir = path.join(outDir, safeName(creatorValue));
      fs.mkdirSync(creatorDir, { recursive: true });
      fs.writeFileSync(path.join(creatorDir, 'online_problem_raw.json'), JSON.stringify({
        project,
        projectId,
        filterKey,
        creator: creatorValue,
        total: result.total,
        fields,
        pages: result.pages,
      }, null, 2), 'utf8');
      fs.writeFileSync(path.join(creatorDir, 'online_problem_flat.json'), JSON.stringify(result.rows, null, 2), 'utf8');
      combinedRows.push(...result.rows);
      results.push({
        creator: creatorValue,
        total: result.total,
        fetchedRows: result.fetchedRows,
        rawPath: path.join(creatorDir, 'online_problem_raw.json'),
        flatPath: path.join(creatorDir, 'online_problem_flat.json'),
      });
    }

    const combinedFlatPath = path.join(outDir, 'online_problem_combined_flat.json');
    const manifestPath = path.join(outDir, 'online_problem_manifest.json');
    fs.writeFileSync(combinedFlatPath, JSON.stringify(combinedRows, null, 2), 'utf8');
    fs.writeFileSync(manifestPath, JSON.stringify({
      project,
      projectId,
      category: '线上问题',
      filterKey,
      creators,
      results,
      combinedRows: combinedRows.length,
      fetchedAt: new Date().toISOString(),
    }, null, 2), 'utf8');

    console.log(JSON.stringify({
      outDir,
      manifestPath,
      combinedFlatPath,
      projectId,
      projectName: project.projectName,
      category: '线上问题',
      filterKey,
      creators,
      results,
      combinedRows: combinedRows.length,
    }, null, 2));
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
