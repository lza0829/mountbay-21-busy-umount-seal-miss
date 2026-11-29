import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { get } from "../api.js";

// 只读核证〔21〕：交回 挂载号 / 集合摘要 / 封印有无 / 已卸灯 / 核对位。
// 数据全部来自后端 /核证/忙点卸封 与 /挂载账（唯一家 忙点卸封表 的派生态）。
export default function 页忙点卸封() {
  const [mounts, setMounts] = useState([]);
  const [seal, setSeal] = useState(null);
  const [err, setErr] = useState("");
  const [search] = useSearchParams();
  const focus = search.get("m") || "";

  const reload = async () => {
    try {
      setErr("");
      const [ms, sf] = await Promise.all([get("/挂载账"), get("/核证/忙点卸封")]);
      setMounts(ms);
      setSeal(sf);
    } catch (e) {
      setErr(String(e.message || e));
    }
  };
  useEffect(() => { reload(); }, []);

  const 已卸 = mounts.filter((m) => m.状态 === "已卸");
  const 缺口 = 已卸.filter((m) => m.缺口);

  return (
    <div className="牌">
      <h1 className="题">忙点卸封核证</h1>
      <p>
        卸成与封印同笔，封印是「已卸」的唯一证据。已卸灯仅在存在活封印时点亮；
        无封印证据（<span className="bad">忙点卸封缺失</span>）时灯灭，禁止恢复可占态。
      </p>
      {err && <pre className="码">{err}</pre>}
      <div className="行">
        <button className="主钮" onClick={reload}>刷新</button>
        <Link className="链钮" to="/忙点闸">回跳忙点页</Link>
      </div>

      {seal && (
        <div className="格网">
          <div className="格"><span className="静">闸口</span><b style={{fontSize:"0.95rem"}}>{seal.闸口}</b></div>
          <div className="格"><span className="静">接写</span><b>{seal.接写 ? "是" : "否"}</b></div>
          <div className="格"><span className="静">封印数</span><b>{seal.汇总?.封印数 ?? "—"}</b></div>
          <div className="格"><span className="静">缺口数</span><b className={缺口.length ? "bad" : ""}>{缺口.length}</b></div>
        </div>
      )}

      <h3>只读核证〔21〕· 挂载号 / 集合摘要 / 封印有无 / 已卸灯 / 核对位</h3>
      <table className="表">
        <thead>
          <tr>
            <th>挂载号</th><th>挂载状态</th><th>集合摘要</th>
            <th>封印有无</th><th>封印号</th><th>已卸灯</th><th>核对位</th><th>错码</th>
          </tr>
        </thead>
        <tbody>
          {mounts.map((m) => (
            <tr key={m.挂载号} className={m.缺口 ? "回滚行" : (focus === m.挂载号 ? "聚焦行" : "")}>
              <td className="path">{m.挂载号}</td>
              <td>{m.状态}</td>
              <td className="path">{m.集合摘要 || "—"}</td>
              <td>{m.封印有无 ? "有" : "无"}</td>
              <td className="path">{m.封印号 || "—"}</td>
              <td>
                <span className={m.已卸灯 ? "徽 挂" : (m.状态 === "已卸" ? "徽 缺" : "徽 卸")}>
                  {m.状态 === "已挂" ? "不适用" : (m.已卸灯 ? "亮" : "灭")}
                </span>
              </td>
              <td className="path 静">{m.核对位}</td>
              <td className="path">{m.错码 || "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>

      {缺口.length > 0 && (
        <p className="bad 页脚">
          忙点卸封缺失：{缺口.map((m) => m.挂载号).join("、")} · 已卸无封印证据，已卸灯已熄灭
        </p>
      )}
    </div>
  );
}
