import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { get, post } from "../api.js";

// 已卸灯：仅当后端核验「已卸 + 有活封印」才亮绿；缺证时灯灭且不得假亮。
// 所有卸封态、集合摘要、核对位均来自 /挂载账（与卸载口、核对口同源）。
function 卸封徽(m) {
  if (m.状态 === "已卸" && m.已卸灯) {
    return <span className="徽 挂" title={`封印 ${m.封印号}`}>已卸 ✓</span>;
  }
  if (m.状态 === "已卸" && m.缺口) {
    return <span className="徽 缺" title={m.错码 || "忙点卸封缺失"}>已卸 ? 缺封</span>;
  }
  return <span className="徽 卸">已卸</span>;
}

export default function 忙点闸() {
  const [mounts, setMounts] = useState([]);
  const [busy, setBusy] = useState([]);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const load = async () => {
    setMounts(await get("/挂载账"));
    setBusy(await get("/忙点闸"));
  };
  useEffect(() => { load().catch((e) => setMsg(String(e))); }, []);

  const 缺口 = mounts.filter((m) => m.状态 === "已卸" && m.缺口);

  async function 占(m) {
    try {
      await post("/演示/占忙点", { 挂载号: m.挂载号, 占用说明: "页面占用" });
      setMsg("已占忙点");
      await load();
    } catch (e) {
      setMsg(String(e));
      await load().catch(() => {});
    }
  }
  async function 试卸(挂载号) {
    try {
      await post(`/mnt/${挂载号}/umount`);
      setMsg("卸载成功");
      await load();
    } catch (e) {
      setMsg("卸载被拒：" + String(e));
    }
  }
  async function 释(忙点号) {
    await post(`/busy/${忙点号}/release`);
    await load();
  }

  return (
    <div className="牌">
      <h2>忙点闸</h2>
      <p>
        占用中禁止卸载；释放后允许卸载。已卸且留有封印的挂载不再可占；
        已卸却缺封印的挂载（「忙点卸封缺失」）同样不可占，且已卸灯不得假亮。
      </p>
      {msg && <p className="静">{msg}</p>}

      <h3>挂载（已卸灯 / 封印 / 核对位与卸载口同源）</h3>
      <table className="表">
        <thead>
          <tr>
            <th>挂载号</th><th>目标</th><th>状态</th><th>占用</th>
            <th>卸封</th><th>集合摘要</th><th>核对位</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          {mounts.map((m) => {
            const 已挂 = m.状态 === "已挂";
            const 可占 = 已挂; // 仅已挂可占；已卸（含缺封）一律不可占
            return (
              <tr key={m.挂载号} className={m.缺口 ? "回滚行" : ""}>
                <td className="path">{m.挂载号}</td>
                <td className="path">{m.目标路径}</td>
                <td>{m.状态 === "已挂"
                  ? <span className="徽 挂">已挂</span>
                  : 卸封徽(m)}</td>
                <td>{m.占用忙点数}</td>
                <td className="静">
                  {m.状态 === "已挂" ? "—" : m.封印有无 ? "有封印" : "缺封印"}
                </td>
                <td className="path">{m.集合摘要 || "—"}</td>
                <td className="path 静">{m.核对位 || "—"}</td>
                <td className="行">
                  <button
                    onClick={() => 占(m)}
                    disabled={!可占}
                    title={已挂 ? "" : "已卸不可再占（忙点卸封缺失/封印未消化）"}
                  >
                    占忙点
                  </button>
                  <button onClick={() => 试卸(m.挂载号)} disabled={!已挂}>尝试卸载</button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      <h3>忙点</h3>
      <table className="表">
        <thead><tr><th>忙点号</th><th>挂载号</th><th>状态</th><th>操作</th></tr></thead>
        <tbody>
          {busy.map((b) => (
            <tr key={b.忙点号}>
              <td className="path">{b.忙点号}</td>
              <td className="path">{b.挂载号}</td>
              <td>{b.状态}</td>
              <td>{b.状态 === "占用" && <button onClick={() => 释(b.忙点号)}>释放</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>

      {缺口.length > 0 && (
        <p className="bad 页脚">
          忙点卸封缺失：{缺口.map((m) => (
            <Link key={m.挂载号} className="链钮" to={`/忙点卸封?m=${m.挂载号}`}>
              {m.挂载号}
            </Link>
          ))} · 已卸无封印证据，已卸灯已熄灭
        </p>
      )}
    </div>
  );
}
