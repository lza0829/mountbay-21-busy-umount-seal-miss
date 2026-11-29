import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { get, post } from "../api.js";

export default function 忙点半截卸载() {
  const [mounts, setMounts] = useState([]);
  const [tickets, setTickets] = useState([]);
  const [ov, setOv] = useState(null);
  const [detail, setDetail] = useState(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [政策, set政策] = useState("卸成才算成");
  const [注入, set注入] = useState("");
  const [search] = useSearchParams();

  const load = async () => {
    const [m, t, o] = await Promise.all([get("/挂载账"), get("/卸载尝试账"), get("/总览")]);
    setMounts(m);
    setTickets(t);
    setOv(o);
  };
  useEffect(() => {
    (async () => {
      await load();
      const uat = search.get("uat");
      if (uat) setDetail(await get(`/uat?id=${uat}`));
    })().catch((e) => setErr(String(e)));
  }, [search]);

  async function 开票(mid) {
    setMsg(`对 ${mid} 开卸载票（${政策}）…`);
    try {
      const v = await post(`/mnt/${mid}/umount/ticket`, { 水位政策: 政策, 注入 });
      setMsg(
        v.回滚否
          ? `票 ${v.尝试号} 半截失败已整票回滚（${v.失败码}），回到点卸前水位`
          : `票 ${v.尝试号} 成功：已卸且零占用`
      );
      await load();
      setDetail(await get(`/uat?id=${v.尝试号}`));
    } catch (e) {
      setMsg("开票被拒：" + String(e));
      await load().catch(() => {});
    }
  }

  async function 占(mid) {
    try {
      await post("/演示/占忙点", { 挂载号: mid, 占用说明: "页面并发占忙" });
      setMsg(`${mid} 已占忙点`);
      await load();
    } catch (e) {
      setMsg("占忙被拒（在途卸载票锁）：" + String(e));
    }
  }

  async function 点尝试号(号) {
    setErr("");
    try {
      setDetail(await get(`/uat?id=${号}`));
    } catch (e) {
      setErr(String(e));
    }
  }

  return (
    <div className="牌">
      <h2>忙点半截卸载 · 同票失败闭</h2>
      <p>
        改已卸与清占忙同票同成败，任一失败整票回到点卸载前水位；尝试号 <code>uat-</code> 可回查，
        回滚水位含挂载状态 + 占用忙点数两维。本刀口无懒卸中间态。
      </p>

      <div className="行">
        <label className="静">水位政策：
          <select value={政策} onChange={(e) => set政策(e.target.value)}>
            <option value="卸成才算成">卸成才算成（忙点检查与改已卸同成败）</option>
            <option value="先清占用再改已卸">先清占用再允许改已卸</option>
          </select>
        </label>
        <label className="静">故障注入（交错自动化）：
          <select value={注入} onChange={(e) => set注入(e.target.value)}>
            <option value="">无</option>
            <option value="clear_busy_fail">clear_busy_fail（清忙失败）</option>
            <option value="mark_unmounted_fail">mark_unmounted_fail（改已卸失败）</option>
            <option value="concurrent_busy">concurrent_busy（并发再占忙）</option>
            <option value="seal_fail">seal_fail（封印补登失败·卸封同票回滚）</option>
          </select>
        </label>
      </div>

      {msg && <p className="静">{msg}</p>}
      {err && <p className="bad">{err}</p>}

      {ov && (
        <div className="格网">
          <div className="格"><span className="静">总览已挂（徽标同源）</span><b>{ov.已挂数}</b></div>
          <div className="格"><span className="静">占用忙点</span><b>{ov.忙点数}</b></div>
          <div className="格"><span className="静">回滚票</span><b>{ov.回滚票数}</b></div>
        </div>
      )}

      <h3>挂载账（状态徽标与占用数同源，不得各说各话）</h3>
      <table className="表">
        <thead><tr><th>挂载号</th><th>名空间入口</th><th>挂载状态</th><th>占用忙点数</th><th>最近尝试号</th><th>卸封</th><th>集合摘要</th><th>操作</th></tr></thead>
        <tbody>
          {mounts.map((m) => (
            <tr key={m.挂载号}>
              <td className="path">{m.挂载号}</td>
              <td className="path"><Link className="链钮" to="/名空间册">{m.名空间键}</Link></td>
              <td>
                <span className={m.状态 === "已挂" ? "徽 挂" : (m.缺口 ? "徽 缺" : "徽 卸")}>
                  {m.状态}
                </span>
              </td>
              <td>{m.占用忙点数}</td>
              <td className="path">
                {m.最近尝试号 ? (
                  <button className="链钮" onClick={() => 点尝试号(m.最近尝试号)}>{m.最近尝试号}</button>
                ) : "—"}
              </td>
              <td className="静">
                {m.状态 === "已挂"
                  ? "—"
                  : m.缺口
                    ? <span className="bad">忙点卸封缺失</span>
                    : (m.封印有无 ? "有封印" : "—")}
              </td>
              <td className="path">{m.集合摘要 || "—"}</td>
              <td className="行">
                <button onClick={() => 占(m.挂载号)} disabled={m.状态 !== "已挂"}>占忙</button>
                <button className="主钮" onClick={() => 开票(m.挂载号)} disabled={m.状态 !== "已挂"}>开卸载票</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>卸载尝试账（尝试号 / 回滚水位）</h3>
      <table className="表">
        <thead>
          <tr><th>尝试号</th><th>挂载号</th><th>政策</th><th>结果</th><th>回滚否</th><th>夹具锁</th><th>点卸前水位</th><th>回滚水位</th><th>封印号</th><th>失败码</th><th></th></tr>
        </thead>
        <tbody>
          {tickets.map((t) => (
            <tr key={t.尝试号} className={t.回滚否 ? "回滚行" : ""}>
              <td className="path">{t.尝试号}</td>
              <td className="path">{t.挂载号}</td>
              <td>{t.水位政策}</td>
              <td>{t.结果}</td>
              <td>{t.回滚否 ? "是" : "否"}</td>
              <td className="path">{t.锁名 || "—"}</td>
              <td className="静">{t.点卸前挂载状态} / 占用 {t.点卸前占用忙点数}</td>
              <td className="静">{t.回滚挂载状态 || "—"} / 占用 {t.回滚占用忙点数}</td>
              <td className="path">{t.封印号 || "—"}</td>
              <td className="path">{t.失败码 || "—"}</td>
              <td><button className="链钮" onClick={() => 点尝试号(t.尝试号)}>核对口</button></td>
            </tr>
          ))}
        </tbody>
      </table>

      {detail && (
        <div className="牌 内牌">
          <h3>核对口 · {detail.尝试号}</h3>
          <p className={detail.valid ? "ok" : "bad"}>{detail.valid ? "valid：账自洽" : "valid：账不自洽"}</p>
          <div className="格网">
            <div className="格"><span className="静">挂载状态</span><b>{detail.挂载状态}</b></div>
            <div className="格"><span className="静">占用忙点数</span><b>{detail.占用忙点数}</b></div>
            <div className="格"><span className="静">回滚否</span><b>{detail.回滚否 ? "是" : "否"}</b></div>
            <div className="格"><span className="静">尝试号</span><b className="path">{detail.尝试号}</b></div>
          </div>
          <p className="静">
            点卸前水位：{detail.点卸前.挂载状态} / 占用 {detail.点卸前.占用忙点数}　·
            回滚水位：{detail.回滚水位.挂载状态 || "—"} / 占用 {detail.回滚水位.占用忙点数}
          </p>
          {detail.卸封 && (
            <p className="静 卸封行">
              卸封：
              {detail.卸封.缺口 ? (
                <span className="bad">忙点卸封缺失 · 已卸灯已灭</span>
              ) : detail.卸封.封印有无 ? (
                <span className="ok">有封印 {detail.卸封.封印号} · 已卸灯{detail.卸封.已卸灯 ? "亮" : "灭"}</span>
              ) : (
                <span className="静">无（已挂）</span>
              )}
              　· 集合摘要 <code>{detail.卸封.集合摘要 || "空"}</code>
              　· 核对位 <code>{detail.卸封.核对位}</code>
              　<Link className="链钮" to="/忙点闸">回跳忙点页</Link>
            </p>
          )}
          {detail.失败码 && <p className="bad">失败码：{detail.失败码}</p>}
        </div>
      )}
    </div>
  );
}
