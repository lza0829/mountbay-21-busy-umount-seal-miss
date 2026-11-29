const base = "/api";
export async function get(path) {
  const r = await fetch(base + path);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}
export async function post(path, body) {
  const r = await fetch(base + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}
// 兼容别名：个别页面历史上用中文名导入
export const 取 = get;
export const 发 = post;
