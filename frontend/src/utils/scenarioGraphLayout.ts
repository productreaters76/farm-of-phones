import type {
  GraphBlockGroupDto,
  GraphEdgeDto,
  GraphEdgeKind,
  GraphNodeDto,
  GraphNodeKind,
  GraphOrientation,
  NodePositionMap,
  ScenarioGraphDto,
} from "../types/protocol";

export interface PositionedGraphNode extends GraphNodeDto {
  row: number;
  lane: number;
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface PositionedGraphEdge extends GraphEdgeDto {
  startX: number;
  startY: number;
  cp1X: number;
  cp1Y: number;
  cp2X: number;
  cp2Y: number;
  endX: number;
  endY: number;
  labelX: number;
  labelY: number;
  isBackEdge: boolean;
}

export interface PositionedBlockContainer extends GraphBlockGroupDto {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface ScenarioGraphLayoutOptions {
  orientation?: GraphOrientation;
  positionOverrides?: NodePositionMap;
}

export interface ScenarioGraphLayout {
  orientation: GraphOrientation;
  nodes: PositionedGraphNode[];
  edges: PositionedGraphEdge[];
  blockContainers: PositionedBlockContainer[];
  totalWidth: number;
  totalHeight: number;
}

const NODE_WIDTH = 252;
const NODE_HEIGHT = 86;
const H_RANK_STRIDE = 334;
const H_LANE_STRIDE = 152;
const V_LANE_STRIDE = 322;
const V_RANK_STRIDE = 148;
const PADDING_X = 88;
const PADDING_Y = 96;

export function sampleBezierEdgePoints(
  edge: Pick<
    PositionedGraphEdge,
    "startX" | "startY" | "cp1X" | "cp1Y" | "cp2X" | "cp2Y" | "endX" | "endY"
  >,
  segments = 24
): Array<{ x: number; y: number }> {
  const pts: Array<{ x: number; y: number }> = [];
  for (let i = 0; i <= segments; i += 1) {
    const t = i / segments;
    const u = 1 - t;
    const b0 = u * u * u;
    const b1 = 3 * u * u * t;
    const b2 = 3 * u * t * t;
    const b3 = t * t * t;
    pts.push({
      x: b0 * edge.startX + b1 * edge.cp1X + b2 * edge.cp2X + b3 * edge.endX,
      y: b0 * edge.startY + b1 * edge.cp1Y + b2 * edge.cp2Y + b3 * edge.endY,
    });
  }
  return pts;
}

function curveHitsAnyObstacle(
  geom: {
    startX: number;
    startY: number;
    cp1X: number;
    cp1Y: number;
    cp2X: number;
    cp2Y: number;
    endX: number;
    endY: number;
  },
  obstacles: PositionedGraphNode[],
  margin = 10
): boolean {
  if (obstacles.length === 0) return false;
  const pts = sampleBezierEdgePoints(geom, 28);
  for (let i = 2; i <= 26; i += 1) {
    const pt = pts[i]!;
    for (const obs of obstacles) {
      if (
        pt.x >= obs.x - margin &&
        pt.x <= obs.x + obs.width + margin &&
        pt.y >= obs.y - margin &&
        pt.y <= obs.y + obs.height + margin
      ) {
        return true;
      }
    }
  }
  return false;
}

export function buildClientFallbackGraph(
  rawSteps: Record<string, unknown>[]
): ScenarioGraphDto {
  if (!rawSteps || rawSteps.length === 0) {
    return {
      nodes: [
        {
          id: "__complete__",
          index: 1,
          title: "🏁 Сценарий готов к сборке",
          action: "complete",
          kind: "terminal",
          block_id: "",
          block_title: "",
          service_id: "",
          branch_only: false,
          ai_connected: false,
          summary_ru: "Добавьте модули или сгенерируйте через Grok AI",
        },
      ],
      edges: [],
      blocks: [],
    };
  }

  const nodes: GraphNodeDto[] = [];
  const edges: GraphEdgeDto[] = [];
  const blocksMap = new Map<string, GraphBlockGroupDto>();

  const nextLinear = (idx: number): string => {
    const curBo = Boolean(rawSteps[idx]?.branch_only);
    let nxt = idx + 1;
    while (!curBo && nxt < rawSteps.length) {
      if (!rawSteps[nxt]?.branch_only) break;
      nxt += 1;
    }
    return nxt >= rawSteps.length
      ? "__complete__"
      : String(rawSteps[nxt]?.id ?? "__complete__");
  };

  rawSteps.forEach((st, idx) => {
    const id = String(st.id ?? `step_${idx + 1}`);
    const action = String(st.action ?? "action");
    let kind: GraphNodeKind = "action";
    let aiConn = false;
    if (action === "ai_branch") {
      kind = "ai_branch";
      aiConn = true;
    } else if (action === "branch_on_element") {
      kind = "branch";
    } else if (action === "pause_for_operator") {
      kind = "pause";
    }

    const blockId = String(st.block_id ?? "");
    const blockTitle = String(st.block_title ?? blockId);
    const serviceId = String(st.service_id ?? "");
    const title = String(st.title ?? "") || `${idx + 1}. ${id}`;

    nodes.push({
      id,
      index: idx + 1,
      title,
      action,
      kind,
      block_id: blockId,
      block_title: blockTitle,
      service_id: serviceId,
      branch_only: Boolean(st.branch_only),
      ai_connected: aiConn,
      summary_ru: String(st.goal ?? st.screen_hint ?? st.text ?? action),
    });

    if (blockId) {
      const grp = blocksMap.get(blockId) ?? {
        block_id: blockId,
        block_title: blockTitle,
        service_id: serviceId,
        step_ids: [],
        has_branch: false,
        has_ai_branch: false,
      };
      grp.step_ids.push(id);
      if (kind === "branch" || kind === "ai_branch") grp.has_branch = true;
      if (kind === "ai_branch") grp.has_ai_branch = true;
      blocksMap.set(blockId, grp);
    }

    if (action === "branch_on_element" && Array.isArray(st.cases)) {
      st.cases.forEach((c: unknown, cIdx: number) => {
        const caseObj = (c ?? {}) as Record<string, unknown>;
        const gotoId = String(caseObj.goto ?? nextLinear(idx));
        edges.push({
          id: `${id}__case_${cIdx}`,
          from_step_id: id,
          to_step_id: gotoId,
          kind: "branch_match",
          label: String(caseObj.label ?? `Ветка ${cIdx + 1}`),
        });
      });
      const defGoto = st.default_goto ? String(st.default_goto) : nextLinear(idx);
      edges.push({
        id: `${id}__default`,
        from_step_id: id,
        to_step_id: defGoto,
        kind: "branch_default",
        label: String(st.default_label ?? "Иначе"),
      });
    } else if (action === "ai_branch" && typeof st.branches === "object" && st.branches) {
      const brMap = st.branches as Record<string, string>;
      const lblMap = (st.branch_labels ?? {}) as Record<string, string>;
      Object.entries(brMap).forEach(([bKey, bTarget]) => {
        edges.push({
          id: `${id}__ai_${bKey}`,
          from_step_id: id,
          to_step_id: String(bTarget),
          kind: "ai_branch",
          label: lblMap[bKey] ?? `🤖 AI: ${bKey}`,
          branch_key: bKey,
        });
      });
      const fbGoto = st.fallback_goto ? String(st.fallback_goto) : nextLinear(idx);
      edges.push({
        id: `${id}__aifb`,
        from_step_id: id,
        to_step_id: fbGoto,
        kind: "ai_fallback",
        label: String(st.fallback_label ?? "🛡️ Резерв без AI"),
      });
    } else if (st.next_step_id) {
      edges.push({
        id: `${id}__explicit`,
        from_step_id: id,
        to_step_id: String(st.next_step_id),
        kind: "explicit",
        label: "Переход",
      });
    } else {
      edges.push({
        id: `${id}__linear`,
        from_step_id: id,
        to_step_id: nextLinear(idx),
        kind: "linear",
        label: "",
      });
    }
  });

  nodes.push({
    id: "__complete__",
    index: rawSteps.length + 1,
    title: "🏁 Сценарий завершен",
    action: "complete",
    kind: "terminal",
    block_id: "",
    block_title: "",
    service_id: "",
    branch_only: false,
    ai_connected: false,
    summary_ru: "Успешное завершение",
  });

  return {
    nodes,
    edges,
    blocks: Array.from(blocksMap.values()),
  };
}

export function computeScenarioGraphLayout(
  graph: ScenarioGraphDto,
  options?: ScenarioGraphLayoutOptions
): ScenarioGraphLayout {
  const orientation: GraphOrientation = options?.orientation ?? "horizontal";
  const overrides: NodePositionMap = options?.positionOverrides ?? {};

  const nodeOrder = new Map<string, number>();
  graph.nodes.forEach((n, idx) => nodeOrder.set(n.id, idx));

  const forwardAdj = new Map<string, GraphEdgeDto[]>();
  graph.nodes.forEach((n) => forwardAdj.set(n.id, []));

  graph.edges.forEach((edge) => {
    const uIdx = nodeOrder.get(edge.from_step_id) ?? 0;
    const vIdx = nodeOrder.get(edge.to_step_id) ?? 0;
    if (vIdx > uIdx) {
      forwardAdj.get(edge.from_step_id)?.push(edge);
    }
  });

  // 1. Compute DAG depth rank along primary flow axis
  const rankMap = new Map<string, number>();
  graph.nodes.forEach((n) => rankMap.set(n.id, 0));

  for (const node of graph.nodes) {
    const baseRank = rankMap.get(node.id) ?? 0;
    const outs = forwardAdj.get(node.id) ?? [];
    for (const edge of outs) {
      const prevRank = rankMap.get(edge.to_step_id) ?? 0;
      if (baseRank + 1 > prevRank) {
        rankMap.set(edge.to_step_id, baseRank + 1);
      }
    }
  }

  let maxNonTerminalRank = 0;
  for (const n of graph.nodes) {
    if (n.id !== "__complete__") {
      maxNonTerminalRank = Math.max(maxNonTerminalRank, rankMap.get(n.id) ?? 0);
    }
  }
  if (rankMap.has("__complete__") && graph.nodes.length > 1) {
    rankMap.set("__complete__", maxNonTerminalRank + 1);
  }

  // 2. Assign secondary lanes: main spine = 0, branch_only = +1 / -1
  const preferredLane = new Map<string, number>();
  for (const n of graph.nodes) {
    preferredLane.set(n.id, n.branch_only ? 1 : 0);
  }

  for (const n of graph.nodes) {
    if (n.kind === "branch" || n.kind === "ai_branch") {
      const outs = forwardAdj.get(n.id) ?? [];
      outs.forEach((edge, idx) => {
        const targetNode = graph.nodes.find((item) => item.id === edge.to_step_id);
        if (!targetNode || targetNode.id === "__complete__") return;
        if (targetNode.branch_only) {
          preferredLane.set(targetNode.id, idx === 0 ? 1 : -1);
        } else if (edge.kind === "ai_fallback" && targetNode.kind === "branch") {
          preferredLane.set(targetNode.id, 0);
        }
      });
    }
  }

  for (const n of graph.nodes) {
    if (n.branch_only) {
      const myLane = preferredLane.get(n.id) ?? 1;
      for (const edge of forwardAdj.get(n.id) ?? []) {
        const tgt = graph.nodes.find((item) => item.id === edge.to_step_id);
        if (tgt?.branch_only) {
          preferredLane.set(tgt.id, myLane);
        }
      }
    }
  }

  const occupied = new Set<string>();
  const finalLane = new Map<string, number>();
  let minLane = 0;
  let maxLane = 0;

  for (const n of graph.nodes) {
    const r = rankMap.get(n.id) ?? 0;
    let lane = preferredLane.get(n.id) ?? 0;
    const candidates = [lane, lane + 1, lane - 1, lane + 2, lane - 2, lane + 3];
    for (const cand of candidates) {
      if (!occupied.has(`${r}:${cand}`)) {
        lane = cand;
        break;
      }
    }
    while (occupied.has(`${r}:${lane}`)) {
      lane += 1;
    }
    occupied.add(`${r}:${lane}`);
    finalLane.set(n.id, lane);
    minLane = Math.min(minLane, lane);
    maxLane = Math.max(maxLane, lane);
  }

  const positionedById = new Map<string, PositionedGraphNode>();
  const positionedNodes: PositionedGraphNode[] = graph.nodes.map((n) => {
    const rank = rankMap.get(n.id) ?? 0;
    const lane = finalLane.get(n.id) ?? 0;
    const laneOffsetIndex = lane - minLane;

    let x: number;
    let y: number;
    if (orientation === "horizontal") {
      x = PADDING_X + rank * H_RANK_STRIDE;
      y = PADDING_Y + laneOffsetIndex * H_LANE_STRIDE;
    } else {
      x = PADDING_X + laneOffsetIndex * V_LANE_STRIDE;
      y = PADDING_Y + rank * V_RANK_STRIDE;
    }

    const custom = overrides[n.id];
    if (custom) {
      x = custom.x;
      y = custom.y;
    }

    const pos: PositionedGraphNode = {
      ...n,
      row: rank,
      lane,
      x,
      y,
      width: NODE_WIDTH,
      height: NODE_HEIGHT,
    };
    positionedById.set(n.id, pos);
    return pos;
  });

  // 3. Obstacle-Avoiding Bezier Edge Routing
  const outgoingByNode = new Map<string, GraphEdgeDto[]>();
  graph.edges.forEach((e) => {
    const arr = outgoingByNode.get(e.from_step_id) ?? [];
    arr.push(e);
    outgoingByNode.set(e.from_step_id, arr);
  });

  const pairSeenCount = new Map<string, number>();
  const positionedEdges: PositionedGraphEdge[] = [];

  for (const edge of graph.edges) {
    const src = positionedById.get(edge.from_step_id);
    const dst = positionedById.get(edge.to_step_id);
    if (!src || !dst) continue;

    const siblings = outgoingByNode.get(edge.from_step_id) ?? [edge];
    const sibIdx = siblings.indexOf(edge);
    const sibSpread =
      siblings.length > 1 ? (sibIdx - (siblings.length - 1) / 2) * 18 : 0;

    const pairKey = `${edge.from_step_id}->${edge.to_step_id}`;
    const parallelIndex = pairSeenCount.get(pairKey) ?? 0;
    pairSeenCount.set(pairKey, parallelIndex + 1);
    const parallelArc = parallelIndex * 54;

    const obstacles = positionedNodes.filter(
      (n) => n.id !== src.id && n.id !== dst.id
    );

    let isBackEdge = false;
    let geom: {
      startX: number;
      startY: number;
      cp1X: number;
      cp1Y: number;
      cp2X: number;
      cp2Y: number;
      endX: number;
      endY: number;
    };

    if (orientation === "horizontal") {
      isBackEdge = dst.x <= src.x;
      if (isBackEdge) {
        const startX = src.x + src.width / 2;
        const startY = src.y;
        const endX = dst.x + dst.width / 2;
        const endY = dst.y;
        const topLoopY = Math.min(startY, endY) - 86 - parallelArc;
        geom = {
          startX,
          startY,
          cp1X: startX,
          cp1Y: topLoopY,
          cp2X: endX,
          cp2Y: topLoopY,
          endX,
          endY,
        };
      } else {
        const startX = src.x + src.width;
        const startY = src.y + src.height / 2 + sibSpread;
        const endX = dst.x;
        const endY = dst.y + dst.height / 2 + (parallelIndex > 0 ? 14 : 0);
        const spanX = Math.max(60, endX - startX);

        geom = {
          startX,
          startY,
          cp1X: startX + spanX * 0.42,
          cp1Y: startY + parallelArc,
          cp2X: endX - spanX * 0.42,
          cp2Y: endY + parallelArc,
          endX,
          endY,
        };

        if (curveHitsAnyObstacle(geom, obstacles, 10)) {
          const betweenObs = obstacles.filter(
            (o) => o.x + o.width > src.x + 8 && o.x < dst.x + dst.width - 8
          );
          const minObsTop = Math.min(
            src.y,
            dst.y,
            ...betweenObs.map((o) => o.y)
          );
          const maxObsBottom = Math.max(
            src.y + src.height,
            dst.y + dst.height,
            ...betweenObs.map((o) => o.y + o.height)
          );

          const candidateCorridorsY = [
            minObsTop - 88 - parallelArc,
            maxObsBottom + 88 + parallelArc,
            minObsTop - 155 - parallelArc,
            maxObsBottom + 155 + parallelArc,
          ];

          for (const detourY of candidateCorridorsY) {
            const goingAbove = detourY < src.y;
            const cand = {
              startX: src.x + src.width - 14,
              startY: goingAbove ? src.y : src.y + src.height,
              cp1X: startX + spanX * 0.16,
              cp1Y: detourY,
              cp2X: endX - spanX * 0.16,
              cp2Y: detourY,
              endX: dst.x + 14,
              endY: goingAbove ? dst.y : dst.y + dst.height,
            };
            geom = cand;
            if (!curveHitsAnyObstacle(cand, obstacles, 8)) {
              break;
            }
          }
        }
      }
    } else {
      isBackEdge = dst.y <= src.y;
      if (isBackEdge) {
        const startX = src.x + src.width;
        const startY = src.y + src.height / 2;
        const endX = dst.x + dst.width;
        const endY = dst.y + dst.height / 2;
        const rightLoopX = Math.max(startX, endX) + 92 + parallelArc;
        geom = {
          startX,
          startY,
          cp1X: rightLoopX,
          cp1Y: startY,
          cp2X: rightLoopX,
          cp2Y: endY,
          endX,
          endY,
        };
      } else {
        const startX = src.x + src.width / 2 + sibSpread * 2;
        const startY = src.y + src.height;
        const endX = dst.x + dst.width / 2 + (parallelIndex > 0 ? 22 : 0);
        const endY = dst.y;
        const spanY = Math.max(48, endY - startY);

        geom = {
          startX,
          startY,
          cp1X: startX + parallelArc,
          cp1Y: startY + spanY * 0.42,
          cp2X: endX + parallelArc,
          cp2Y: endY - spanY * 0.42,
          endX,
          endY,
        };

        if (curveHitsAnyObstacle(geom, obstacles, 10)) {
          const betweenObs = obstacles.filter(
            (o) => o.y + o.height > src.y + 8 && o.y < dst.y + dst.height - 8
          );
          const minObsLeft = Math.min(
            src.x,
            dst.x,
            ...betweenObs.map((o) => o.x)
          );
          const maxObsRight = Math.max(
            src.x + src.width,
            dst.x + dst.width,
            ...betweenObs.map((o) => o.x + o.width)
          );

          const candidateCorridorsX = [
            minObsLeft - 96 - parallelArc,
            maxObsRight + 96 + parallelArc,
            minObsLeft - 170 - parallelArc,
            maxObsRight + 170 + parallelArc,
          ];

          for (const detourX of candidateCorridorsX) {
            const goingLeft = detourX < src.x;
            const cand = {
              startX: goingLeft ? src.x : src.x + src.width,
              startY: src.y + src.height - 14,
              cp1X: detourX,
              cp1Y: startY + spanY * 0.16,
              cp2X: detourX,
              cp2Y: endY - spanY * 0.16,
              endX: goingLeft ? dst.x : dst.x + dst.width,
              endY: dst.y + 14,
            };
            geom = cand;
            if (!curveHitsAnyObstacle(cand, obstacles, 8)) {
              break;
            }
          }
        }
      }
    }

    const midX =
      0.125 * geom.startX +
      0.375 * geom.cp1X +
      0.375 * geom.cp2X +
      0.125 * geom.endX;
    const midY =
      0.125 * geom.startY +
      0.375 * geom.cp1Y +
      0.375 * geom.cp2Y +
      0.125 * geom.endY;

    positionedEdges.push({
      ...edge,
      ...geom,
      labelX: midX,
      labelY: midY,
      isBackEdge,
    });
  }

  // De-collide edge label pills so two labels never overlap
  const placedLabels: Array<{ x: number; y: number }> = [];
  for (const e of positionedEdges) {
    if (!e.label) continue;
    let ly = e.labelY;
    for (let attempt = 0; attempt < 6; attempt += 1) {
      const clash = placedLabels.some(
        (p) => Math.abs(p.x - e.labelX) < 126 && Math.abs(p.y - ly) < 23
      );
      if (!clash) break;
      ly += attempt % 2 === 0 ? -24 : 26 * (attempt + 1) * 0.5;
    }
    e.labelY = ly;
    placedLabels.push({ x: e.labelX, y: ly });
  }

  const blockContainers: PositionedBlockContainer[] = [];
  for (const blk of graph.blocks) {
    const members = blk.step_ids
      .map((id) => positionedById.get(id))
      .filter((item): item is PositionedGraphNode => Boolean(item));
    if (members.length === 0) continue;
    const minX = Math.min(...members.map((m) => m.x)) - 20;
    const minY = Math.min(...members.map((m) => m.y)) - 34;
    const maxX = Math.max(...members.map((m) => m.x + m.width)) + 20;
    const maxY = Math.max(...members.map((m) => m.y + m.height)) + 18;
    blockContainers.push({
      ...blk,
      x: minX,
      y: minY,
      width: maxX - minX,
      height: maxY - minY,
    });
  }

  const maxRight = Math.max(
    480,
    ...positionedNodes.map((n) => n.x + n.width),
    ...positionedEdges.map((e) => Math.max(e.cp1X, e.cp2X))
  );
  const maxBottom = Math.max(
    360,
    ...positionedNodes.map((n) => n.y + n.height),
    ...positionedEdges.map((e) => Math.max(e.cp1Y, e.cp2Y))
  );

  return {
    orientation,
    nodes: positionedNodes,
    edges: positionedEdges,
    blockContainers,
    totalWidth: maxRight + PADDING_X,
    totalHeight: maxBottom + PADDING_Y,
  };
}

export function edgeStrokeColor(kind: GraphEdgeKind, traversed: boolean): string {
  if (traversed) return "#10b981";
  if (kind === "ai_branch") return "#c084fc";
  if (kind === "ai_fallback") return "#38bdf8";
  if (kind === "branch_match") return "#f59e0b";
  if (kind === "branch_default") return "#94a3b8";
  if (kind === "explicit") return "#60a5fa";
  return "#475569";
}
