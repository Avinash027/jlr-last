import React, { useState, useEffect, useMemo, useRef } from 'react';
import {
  ReactFlow,
  Controls,
  Background,
  applyNodeChanges,
  applyEdgeChanges,
  Handle,
  Position,
  useNodesState,
  useEdgesState,
  ReactFlowProvider,
  useReactFlow,
  useStore,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import dagre from 'dagre';
import { MapPin, Layers, Briefcase, Users, FileText, ChevronDown, CheckCircle, AlertTriangle, GitCommit, FileVideo2, Maximize, Activity } from 'lucide-react';

const dagreGraph = new dagre.graphlib.Graph();
dagreGraph.setDefaultEdgeLabel(() => ({}));

const getLayoutedElements = (nodes, edges, direction = 'LR') => {
  const isHorizontal = direction === 'LR';
  dagreGraph.setGraph({ rankdir: direction, ranksep: 200, nodesep: 50 }); // widened specifically for LR reading

  nodes.forEach((node) => {
    dagreGraph.setNode(node.id, { width: 300, height: 100 });
  });

  edges.forEach((edge) => {
    dagreGraph.setEdge(edge.source, edge.target);
  });

  dagre.layout(dagreGraph);

  const newNodes = nodes.map((node) => {
    const nodeWithPosition = dagreGraph.node(node.id);
    return {
      ...node,
      targetPosition: isHorizontal ? 'left' : 'top',
      sourcePosition: isHorizontal ? 'right' : 'bottom',
      position: {
        x: nodeWithPosition.x - 300 / 2,
        y: nodeWithPosition.y - 100 / 2,
      },
    };
  });

  return { nodes: newNodes, edges };
};

function FlowCanvas() {
  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);
  const [masterData, setMasterData] = useState(null);
  const [loading, setLoading] = useState(true);

  const masterDataRef = useRef(null);
  const edgesRef = useRef([]);
  const hasCentered = useRef(false);
  const { fitView } = useReactFlow();
  
  const width = useStore(s => s.width);
  const height = useStore(s => s.height);

  useEffect(() => { masterDataRef.current = masterData; }, [masterData]);
  useEffect(() => { edgesRef.current = edges; }, [edges]);

  // Guaranteed center positioning the exact moment the tab becomes visible on user's screen (fires exactly once)
  useEffect(() => {
    if (width > 0 && height > 0 && !loading && nodes.length > 0 && !hasCentered.current) {
      hasCentered.current = true;
      setTimeout(() => {
        fitView({ nodes: [{ id: 'root-line' }], padding: 0.5, maxZoom: 1.2, duration: 800 });
      }, 50);
    }
  }, [width, height, loading, fitView, nodes.length]);

  const nodeTypes = useMemo(() => ({
    elementNode: CustomNode,
  }), []);

  useEffect(() => {
    async function loadData() {
      try {
        const [linesData, modelsData, stData, opData, gspasData, treeData] = await Promise.all([
          window.api('/erp/lines'),
          window.api('/erp/models'),
          window.api('/erp/stations'),
          window.api('/admin/operators-list'),
          window.api('/erp/gspas'),
          window.api('/erp/tree')
        ]);
        
        const allMaps = [];
        treeData.forEach(l => l.stations.forEach(s => s.gspas.forEach(g => 
          allMaps.push({ gspas_id: g._id, station_id: s._id, operator_id: g.operator_id || null })
        )));

        const data = { 
          lines: linesData || [], 
          models: modelsData || [], 
          stations: stData || [], 
          operators: opData?.operators || opData || [], 
          gspas: gspasData || [], 
          maps: allMaps 
        };
        setMasterData(data);
        
        // Build Master Root Node
        const initialNodes = [{
          id: 'root-line',
          type: 'elementNode',
          data: { 
            label: 'JLR Manufacturing', 
            sub: 'Select Master Line', 
            icon: Activity, 
            color: 'bg-indigo-600',
            expanded: false,
            level: 'root',
            raw: {},
            onExpand: () => handleExpandNode('root-line', 'root', {})
          },
          position: { x: 0, y: 0 }
        }];
        
        const { nodes: layoutedNodes, edges: layoutedEdges } = getLayoutedElements(initialNodes, []);
        setNodes(layoutedNodes);
        setEdges(layoutedEdges);
        setLoading(false);

        setTimeout(() => fitView({ duration: 800 }), 100);
      } catch (e) {
        console.error("Failed to load Master ERP Data:", e);
      }
    }
    loadData();
  }, [fitView, setNodes, setEdges]); // Only runs on mount

  const handleExpandNode = async (parentId, type, rawData) => {
    const md = masterDataRef.current;
    const currentEdges = edgesRef.current;
    
    // We'll collect the IDs of brand new nodes to focus the camera
    let newFocusIds = [];

    setNodes(nds => {
      const parentNode = nds.find(n => n.id === parentId);
      const isExpanded = parentNode?.data?.expanded;

      if (isExpanded) {
        const childrenEdges = currentEdges.filter(e => e.source === parentId);
        const childIds = childrenEdges.map(e => e.target);
        const collapseRecursive = (ids) => {
          let toRemove = [...ids];
          ids.forEach(id => {
            const nested = currentEdges.filter(e => e.source === id).map(e => e.target);
            toRemove = [...toRemove, ...collapseRecursive(nested)];
          });
          return toRemove;
        };
        const allToRemove = collapseRecursive(childIds);
        
        const remainingNodes = nds.filter(n => !allToRemove.includes(n.id)).map(n => 
          n.id === parentId ? { ...n, data: { ...n.data, expanded: false } } : n
        );
        const remainingEdges = currentEdges.filter(e => !allToRemove.includes(e.target));
        
        const { nodes: layoutedNodes, edges: layoutedEdges } = getLayoutedElements(remainingNodes, remainingEdges);
        setEdges(layoutedEdges);
        
        setTimeout(() => fitView({ nodes: [{ id: parentId }], duration: 800, padding: 0.5 }), 50);
        return layoutedNodes;
      }

      let newNodes = [];
      let newEdges = [];
      let newFocusIds = [{ id: parentId }];

      if (type === 'root') {
        md.lines.forEach((ln, i) => {
          const id = `line-${ln.line_code}`;
          newFocusIds.push({ id });
          newNodes.push({
            id, type: 'elementNode',
            data: { label: ln.name, sub: ln.line_code, icon: MapPin, color: 'bg-indigo-500', level: 'line', raw: ln, 
                    onExpand: () => handleExpandNode(id, 'line', ln) }
          });
          newEdges.push({ id: `e-${parentId}-${id}`, source: parentId, target: id, animated: true, style: { stroke: '#6366f1' } });
        });
      }

      if (type === 'line') {
        // Find distinct families for models
        const families = [...new Set(md.models.map(m => m.family))];
        families.forEach((fam, i) => {
          if (!fam) return;
          const id = `fam-${fam}-${parentId}`;
          newFocusIds.push({ id });
          newNodes.push({
            id, type: 'elementNode',
            data: { label: fam, sub: 'Model Family', icon: Layers, color: 'bg-fuchsia-600', level: 'family', raw: { family: fam, line: rawData }, 
                    onExpand: () => handleExpandNode(id, 'family', { family: fam, line: rawData }) }
          });
          newEdges.push({ id: `e-${parentId}-${id}`, source: parentId, target: id, animated: true, style: { stroke: '#c026d3' } });
        });
      }
      
      if (type === 'family') {
        // Find models within family
        const familyModels = md.models.filter(m => m.family === rawData.family);
        familyModels.forEach(m => {
          const id = `model-${m._id}-${parentId}`;
          newFocusIds.push({ id });
          newNodes.push({
            id, type: 'elementNode',
            data: { label: m.name, sub: m.model_code, icon: Maximize, color: 'bg-purple-600', level: 'model', raw: { model: m, line: rawData.line }, 
                    onExpand: () => handleExpandNode(id, 'model', { model: m, line: rawData.line }) }
          });
          newEdges.push({ id: `e-${parentId}-${id}`, source: parentId, target: id, animated: true, style: { stroke: '#9333ea' } });
        });
      }

      if (type === 'model') {
        const matchingStations = md.stations.filter(s => s.line_code === rawData.line.line_code);
        
        // Group stations by chunks of 5 mathematically to prevent massive vertical sprawl
        const chunkSize = 5;
        const groups = [];
        for (let i = 0; i < matchingStations.length; i += chunkSize) {
            groups.push(matchingStations.slice(i, i + chunkSize));
        }

        groups.forEach((group, idx) => {
          const start = idx * chunkSize + 1;
          const end = start + group.length - 1;
          const id = `stgroup-${start}-${end}-${parentId}`;
          newFocusIds.push({ id });
          
          newNodes.push({
            id, type: 'elementNode',
            data: { label: `Stations ${start}-${end}`, sub: `${group.length} Stations`, icon: Briefcase, color: 'bg-emerald-700', level: 'stationGroup', raw: { group, model: rawData.model },
                    onExpand: () => handleExpandNode(id, 'stationGroup', { group, model: rawData.model }) }
          });
          newEdges.push({ id: `e-${parentId}-${id}`, source: parentId, target: id, animated: true, style: { stroke: '#047857' } });
        });
      }

      if (type === 'stationGroup') {
        rawData.group.forEach(st => {
          const id = `station-${st._id}-${parentId}`;
          newFocusIds.push({ id });
          newNodes.push({
            id, type: 'elementNode',
            data: { label: st.station_code, sub: st.name, icon: Briefcase, color: 'bg-emerald-500', level: 'station', raw: st,
                    onExpand: () => handleExpandNode(id, 'station', { station: st, model: rawData.model }) }
          });
          newEdges.push({ id: `e-${parentId}-${id}`, source: parentId, target: id, animated: true, style: { stroke: '#10b981' } });
        });
      }

      if (type === 'station') {
        const ops = md.operators.filter(o => {
          const isDirect = o.working_station_ids && o.working_station_ids.includes(rawData.station._id);
          const stNum = rawData.station.station_number || '';
          const opNum = o.station_number || '';
          return isDirect || (opNum && stNum && opNum.replace('ST-','') === stNum.replace('ST-',''));
        });
        
        ops.forEach(op => {
          const id = `qps-${op._id}-${parentId}`;
          newFocusIds.push({ id });
          newNodes.push({
            id, type: 'elementNode',
            data: { label: op.qps_id, sub: op.name || op.username, icon: Users, color: 'bg-blue-600', level: 'qps', raw: op,
                    onExpand: () => handleExpandNode(id, 'qps', { operator: op, station: rawData.station, model: rawData.model }) }
          });
          newEdges.push({ id: `e-${parentId}-${id}`, source: parentId, target: id, animated: true, style: { stroke: '#3b82f6' } });
        });
      }

      if (type === 'qps') {
        const maps = md.maps.filter(m => m.station_id === rawData.station._id && (m.operator_id === rawData.operator._id || m.operator_id === null));
        const gspasRecords = md.gspas.filter(g => maps.some(m => m.gspas_id === g._id) && (g.model_code === rawData.model.model_code || !g.model_code));
        
        gspasRecords.forEach(g => {
          const id = `gspas-${g._id}-${parentId}`;
          newFocusIds.push({ id });
          newNodes.push({
            id, type: 'elementNode',
            data: { label: g.gspas_number, sub: g.process_title, icon: FileText, color: 'bg-cyan-600', level: 'gspas', raw: g,
                    onExpand: () => handleExpandNode(id, 'gspas', g) }
          });
          newEdges.push({ id: `e-${parentId}-${id}`, source: parentId, target: id, animated: true, style: { stroke: '#06b6d4' } });
        });
      }

      if (type === 'gspas') {
        window.api(`/erp/gspas/${rawData._id}/structure`).then(res => {
           setNodes(currentNodes => {
             let payloadNodes = [];
             let payloadEdges = [];
             
             (res.elements||[]).forEach(el => {
                const id = `elem-${el.elem_no}-${parentId}`;
                newFocusIds.push({ id });
                payloadNodes.push({
                  id, type: 'elementNode',
                  data: { label: `Step ${el.elem_no}`, sub: el.elem_text, icon: CheckCircle, color: 'bg-teal-600', level: 'element', raw: el }
                });
                payloadEdges.push({ id: `e-${parentId}-${id}`, source: parentId, target: id, style: { stroke: '#0d9488' } });
             });

             (res.fmea||[]).forEach((f, i) => {
                const id = `fmea-${i}-${parentId}`;
                newFocusIds.push({ id });
                payloadNodes.push({
                  id, type: 'elementNode',
                  data: { label: `FMEA: RPN ${f.rpn || 'N/A'}`, sub: f.failure_mode || 'Risk Assessment', icon: AlertTriangle, color: 'bg-orange-600', level: 'element', raw: f }
                });
                payloadEdges.push({ id: `e-${parentId}-${id}`, source: parentId, target: id, style: { stroke: '#ea580c' } });
             });

             (res.control_plan||[]).forEach((c, i) => {
                const id = `cp-${i}-${parentId}`;
                newFocusIds.push({ id });
                payloadNodes.push({
                  id, type: 'elementNode',
                  data: { label: `Control Plan`, sub: c.characteristics || 'Inspection', icon: GitCommit, color: 'bg-emerald-600', level: 'element', raw: c }
                });
                payloadEdges.push({ id: `e-${parentId}-${id}`, source: parentId, target: id, style: { stroke: '#059669' } });
             });

             (res.videos||[]).forEach((v, i) => {
                const id = `wes-${i}-${parentId}`;
                newFocusIds.push({ id });
                payloadNodes.push({
                  id, type: 'elementNode',
                  data: { label: `WES Validation`, sub: v.name || v.video_id, icon: FileVideo2, color: 'bg-rose-600', level: 'element', raw: v }
                });
                payloadEdges.push({ id: `e-${parentId}-${id}`, source: parentId, target: id, style: { stroke: '#e11d48' } });
             });
             
             const expandedNodes = currentNodes.map(n => n.id === parentId ? { ...n, data: { ...n.data, expanded: true } } : n);
             const { nodes: layoutedNodes, edges: layoutedEdges } = getLayoutedElements([...expandedNodes, ...payloadNodes], [...currentEdges, ...payloadEdges]);
             setEdges(layoutedEdges);
             
             // Snap focus to the newly expanded quality nodes beautifully
             setTimeout(() => fitView({ nodes: newFocusIds, duration: 1000, padding: 0.2 }), 100);
             return layoutedNodes;
           });
        });
        return nds; 
      }

      if (newNodes.length === 0 && type !== 'gspas') return nds;

      const expandedNodes = nds.map(n => n.id === parentId ? { ...n, data: { ...n.data, expanded: true } } : n);
      const { nodes: layoutedNodes, edges: layoutedEdges } = getLayoutedElements([...expandedNodes, ...newNodes], [...currentEdges, ...newEdges]);
      setEdges(layoutedEdges);
      
      // Auto-focus camera on the newly created nodes pushing parents to the left edge of screen
      setTimeout(() => {
        fitView({ nodes: newFocusIds, duration: 800, padding: 0.2, minZoom: 0.5, maxZoom: 1 });
      }, 50);

      return layoutedNodes;
    });
  };

  const handleViewFull = async () => {
    setLoading(true);
    const md = masterDataRef.current;
    
    // Load every single component terminal node instantly from python backend dict builder
    const fullStruct = await window.api("/erp/gspas_structures_bulk");
    
    let fullNodes = [];
    let fullEdges = [];

    const rootId = 'root-line';
    fullNodes.push({ id: rootId, type: 'elementNode', data: { label: 'JLR Master Line', sub: 'Root Factory Hub', icon: Activity, color: 'bg-indigo-600', level: 'root', expanded: true } });

    md.lines.forEach(ln => {
      const lineId = `line-${ln.line_code}`;
      fullNodes.push({ id: lineId, type: 'elementNode', data: { label: ln.name, sub: ln.line_code, icon: MapPin, color: 'bg-indigo-500', expanded: true } });
      fullEdges.push({ id: `e-${rootId}-${lineId}`, source: rootId, target: lineId, style: { stroke: '#6366f1' }});

      const families = [...new Set(md.models.map(m => m.family))].filter(Boolean);
      families.forEach(fam => {
        const famId = `fam-${fam}-${lineId}`;
        fullNodes.push({ id: famId, type: 'elementNode', data: { label: fam, sub: 'Model Family', icon: Layers, color: 'bg-fuchsia-600', expanded: true }});
        fullEdges.push({ id: `e-${lineId}-${famId}`, source: lineId, target: famId, style: { stroke: '#c026d3' }});

        const fm = md.models.filter(m => m.family === fam);
        fm.forEach(m => {
          const modId = `model-${m._id}-${famId}`;
          fullNodes.push({ id: modId, type: 'elementNode', data: { label: m.name, sub: m.model_code, icon: Maximize, color: 'bg-purple-600', expanded: true }});
          fullEdges.push({ id: `e-${famId}-${modId}`, source: famId, target: modId, style: { stroke: '#9333ea' }});

          const ms = md.stations.filter(s => s.line_code === ln.line_code);
          const chunk = 5;
          for (let i = 0; i < ms.length; i += chunk) {
            const grp = ms.slice(i, i + chunk);
            const start = i + 1;
            const end = i + grp.length;
            const grpId = `stgroup-${start}-${end}-${modId}`;
            fullNodes.push({ id: grpId, type: 'elementNode', data: { label: `Stations ${start}-${end}`, sub: `${grp.length} Stations`, icon: Briefcase, color: 'bg-emerald-700', expanded: true }});
            fullEdges.push({ id: `e-${modId}-${grpId}`, source: modId, target: grpId, style: { stroke: '#047857' }});

            grp.forEach(st => {
              const stId = `station-${st._id}-${grpId}`;
              fullNodes.push({ id: stId, type: 'elementNode', data: { label: st.station_code, sub: st.name, icon: Briefcase, color: 'bg-emerald-500', expanded: true }});
              fullEdges.push({ id: `e-${grpId}-${stId}`, source: grpId, target: stId, style: { stroke: '#10b981' }});

              const ops = md.operators.filter(o => {
                const isDirect = o.working_station_ids && o.working_station_ids.includes(st._id);
                const stNum = st.station_number || '';
                const opNum = o.station_number || '';
                return isDirect || (opNum && stNum && opNum.replace('ST-','') === stNum.replace('ST-',''));
              });
              ops.forEach(op => {
                const qpsId = `qps-${op._id}-${stId}`;
                fullNodes.push({ id: qpsId, type: 'elementNode', data: { label: op.qps_id, sub: op.name, icon: Users, color: 'bg-blue-600', expanded: true }});
                fullEdges.push({ id: `e-${stId}-${qpsId}`, source: stId, target: qpsId, style: { stroke: '#3b82f6' }});

                const maps = md.maps.filter(mp => mp.station_id === st._id && (mp.operator_id === op._id || mp.operator_id === null));
                const grecs = md.gspas.filter(g => maps.some(mp => mp.gspas_id === g._id) && (g.model_code === m.model_code || !g.model_code));
                
                grecs.forEach(g => {
                   const gspasId = `gspas-${g._id}-${qpsId}`;
                   fullNodes.push({ id: gspasId, type: 'elementNode', data: { label: g.gspas_number, sub: g.process_title, icon: FileText, color: 'bg-cyan-600', expanded: true }});
                   fullEdges.push({ id: `e-${qpsId}-${gspasId}`, source: qpsId, target: gspasId, style: { stroke: '#06b6d4' }});

                   const res = fullStruct[g._id] || {elements:[], fmea:[], control_plan:[], videos:[]};
                   
                   (res.elements||[]).forEach(el => {
                      const eid = `elem-${el.elem_no}-${gspasId}`;
                      fullNodes.push({ id: eid, type: 'elementNode', data: { label: `Step ${el.elem_no}`, sub: el.elem_text, icon: CheckCircle, color: 'bg-teal-600', level: 'element', raw: el }});
                      fullEdges.push({ id: `e-${gspasId}-${eid}`, source: gspasId, target: eid, style: { stroke: '#0d9488' } });
                   });
                   (res.fmea||[]).forEach((f, fi) => {
                      const fid = `fmea-${fi}-${gspasId}`;
                      fullNodes.push({ id: fid, type: 'elementNode', data: { label: `FMEA: RPN ${f.rpn||'N/A'}`, sub: f.failure_mode || 'Risk Assessment', icon: AlertTriangle, color: 'bg-orange-600', level: 'element', raw: f }});
                      fullEdges.push({ id: `e-${gspasId}-${fid}`, source: gspasId, target: fid, style: { stroke: '#ea580c' } });
                   });
                   (res.control_plan||[]).forEach((c, ci) => {
                      const cid = `cp-${ci}-${gspasId}`;
                      fullNodes.push({ id: cid, type: 'elementNode', data: { label: `Control Plan`, sub: c.characteristics || 'Inspection', icon: GitCommit, color: 'bg-emerald-600', level: 'element', raw: c }});
                      fullEdges.push({ id: `e-${gspasId}-${cid}`, source: gspasId, target: cid, style: { stroke: '#059669' } });
                   });
                   (res.videos||[]).forEach((v, vi) => {
                      const vid = `wes-${vi}-${gspasId}`;
                      fullNodes.push({ id: vid, type: 'elementNode', data: { label: `WES Validation`, sub: v.name || v.video_id, icon: FileVideo2, color: 'bg-rose-600', level: 'element', raw: v }});
                      fullEdges.push({ id: `e-${gspasId}-${vid}`, source: gspasId, target: vid, style: { stroke: '#e11d48' } });
                   });
                });
              });
            });
          }
        });
      });
    });

    const { nodes: layoutedNodes, edges: layoutedEdges } = getLayoutedElements(fullNodes, fullEdges);
    setNodes(layoutedNodes);
    setEdges(layoutedEdges);
    setLoading(false);
    setTimeout(() => fitView({ duration: 1200, padding: 0.1 }), 250);
  };

  if (loading) return <div className="flex h-screen w-full items-center justify-center text-slate-400">Booting LR Infinite Canvas...</div>;

  return (
    <div className="relative w-full h-full">
      <button 
        onClick={handleViewFull}
        className="absolute top-4 right-4 z-50 bg-gradient-to-r from-blue-600 to-purple-600 hover:from-blue-500 hover:to-purple-500 px-6 py-2.5 rounded-full font-black text-xs text-white tracking-widest shadow-[0_0_20px_rgba(147,51,234,0.3)] transition-all hover:scale-105 active:scale-95"
      >
        VIEW FULL SYSTEM
      </button>
      <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      onNodesChange={onNodesChange}
      onEdgesChange={onEdgesChange}
      fitView
      onInit={(instance) => {
        setTimeout(() => {
          instance.fitView({ nodes: [{ id: 'root-line' }], padding: 0.5, maxZoom: 1.2, duration: 800 });
        }, 150);
      }}
      attributionPosition="bottom-right"
      className="dark"
      minZoom={0.1}
      maxZoom={2}
    >
      <Background gap={30} size={1.5} color="#334155" />
      <Controls showInteractive={false} className="bg-slate-800 border-slate-700 fill-slate-300" />
    </ReactFlow>
    </div>
  );
}

export default function App() {
  return (
    <div style={{ width: '100%', height: '800px', background: '#0f172a', borderRadius: '16px', border: '1px solid #1e293b', overflow: 'hidden' }}>
      <ReactFlowProvider>
        <FlowCanvas />
      </ReactFlowProvider>
    </div>
  )
}

function CustomNode({ data }) {
  const Icon = data.icon;
  return (
    <div className={`px-4 py-3 shadow-xl rounded-xl border border-slate-700/60 bg-slate-900/90 min-w-[240px] max-w-[320px] backdrop-blur-md transition-all ${data.expanded ? 'ring-2 ring-slate-500 shadow-slate-500/20' : 'hover:border-slate-500'}`}>
      <Handle type="target" position={Position.Left} className="!w-3 !h-3 !bg-slate-400 !border-2 !border-slate-800" />
      
      <div className="flex items-center">
        <div className={`p-2 rounded-lg ${data.color} bg-opacity-20 mr-3`}>
          <Icon className={`w-6 h-6 ${data.color.replace('bg-', 'text-')}`} />
        </div>
        <div className="flex flex-col flex-1 overflow-hidden">
          <span className="text-base font-bold text-slate-100 truncate">{data.label}</span>
          {data.sub && <span className="text-xs text-slate-400 truncate mt-0.5">{data.sub}</span>}
        </div>
        {data.level !== 'element' && (
           <button onClick={data.onExpand} className="ml-3 p-1.5 hover:bg-slate-800 rounded-full transition-colors cursor-pointer text-slate-500 hover:text-white pointer-events-auto">
             <ChevronDown className={`w-5 h-5 transition-transform ${data.expanded ? 'rotate-90 text-white' : '-rotate-90'}`} />
           </button>
        )}
      </div>

      <Handle type="source" position={Position.Right} className="!w-3 !h-3 !bg-slate-400 !border-2 !border-slate-800" />
    </div>
  );
}
