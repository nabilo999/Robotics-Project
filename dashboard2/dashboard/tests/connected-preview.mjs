// npm dependencies only. Loopback fixture, no proxy, real robot transport or shell actions.
import {createServer} from 'vite';
import react from '@vitejs/plugin-react';
import {WebSocketServer} from 'ws';
import {fileURLToPath} from 'node:url';

const origin='http://127.0.0.1:5194';
const cameras=['right_head','left_head','center_head','left_gripper','right_gripper'].map((id,i)=>({
  id,label:id.replace('_',' ')+' camera',topic:'/fixture/'+i,message_type:'sensor_msgs/Image'
}));
const frames=cameras.map((_,i)=>Buffer.from(Array.from({length:160*100*3},(_,j)=>{
  const x=Math.floor(j/3)%160,y=Math.floor(j/480);
  const box=x>52 && x<108 && y>28 && y<82;
  return box?[246,169,68][j%3]:[26+i*10,65,96+y][j%3];
})).toString('base64'));
const width=120,height=80,rotation={x:0,y:0,z:0,w:1},position={x:0,y:0,z:0};
const data=Array.from({length:width*height},(_,i)=>{
  const x=i%width,y=Math.floor(i/width);
  return x===0||x===119||y===0||y===79||(x===40&&y<56)||(x===80&&y>25)?100:0;
});
const map={info:{width,height,resolution:.1,origin:{position:{x:-6,y:-4,z:0},orientation:rotation}},data};
let active='navigation',mode='patrol',stopped=false,running=true,detect=true;
const ws=new WebSocketServer({host:'127.0.0.1',port:9194});
ws.on('connection',client=>{
  const topics=new Set();
  client.on('message',raw=>{
    let msg;
    try{msg=JSON.parse(raw)}catch{return}
    if(msg.op==='subscribe')topics.add(msg.topic);
    if(msg.op==='unsubscribe')topics.delete(msg.topic);
  });
  const timer=setInterval(()=>{
    const now=Date.now(),stamp={sec:Math.floor(now/1000),nanosec:now%1000*1e6};
    const header={stamp,frame_id:'map'};
    const tf=(parent,child)=>({header:{stamp,frame_id:parent},child_frame_id:child,transform:{rotation,translation:position}});
    const messages={'/map':{header,...map},'/joint_states':{header,name:[],position:[]},
      '/tf':{transforms:[tf('map','odom'),tf('odom','base_link'),tf('base_link','laser')]},
      '/scan_filtered':{header:{stamp,frame_id:'laser'},angle_min:0,angle_increment:Math.PI/90,range_min:.05,range_max:9,ranges:Array(180).fill(1.6)},
      '/amcl_pose':{header,pose:{pose:{position,orientation:rotation},covariance:Array(36).fill(0)}},
      '/navigate_to_pose/_action/status':{status_list:[]}};
    if(running)cameras.forEach(({topic},i)=>messages[topic]={header,width:160,height:100,step:480,encoding:'rgb8',data:frames[i]});
    for(const topic of topics)if(messages[topic]&&client.readyState===1)client.send(JSON.stringify({op:'publish',topic,msg:messages[topic]}));
  },180);
  client.on('close',()=>clearInterval(timer));
});
function respond(path,body){
  if(path==='/api/monitoring/mode'){mode=body.mode;active=mode==='patrol'?'navigation':null}
  if(path==='/api/monitoring/stop')stopped=true;
  if(path==='/api/monitoring/enable')stopped=false;
  if(path==='/api/monitoring/reset'){active=null;mode=null}
  if(path==='/api/modes/navigation/start'){mode='patrol';active='navigation'}
  if(path==='/api/modes/stop')active=null;
  if(path.startsWith('/api/monitoring'))return {version:1,mode,phase:stopped?'waiting':mode?'ready':'idle',stopped,driver_lease_available:false};
  if(path==='/api/status')return {ok:true,robot_connected:true,rosbridge_port:9194,active_mode:active,processes:active?{'mode:navigation':{running:true,command:['map:=/mock/lab/map.yaml']}}:{}};
  if(path==='/api/robot/readiness')return {server_ok:true,homed:true,stowed:true,runstop_engaged:stopped,battery_soc:81,charging:false,plugged_in:false,dongle_connected:true,stow_offenders:[]};
  if(path==='/api/maps')return {maps:[{name:'lab',needs_setup:false}]};
  if(path.endsWith('/layer/occupancy'))return {width,height,resolution:.1,origin:[-6,-4,0],pixels:data.map(v=>v?0:254)};
  if(path.startsWith('/api/maps/lab/'))return {locations:[],landmarks:[],waypoints:[],dock:null};
  if(path==='/api/navigation/clearance')return {editable:true,enabled:false,person_m:.5,robot_m:.45};
  if(path==='/api/automation')return {state:'idle',busy:false};
  if(path.startsWith('/api/camera/')){
    if(path.endsWith('/stop'))running=false;
    if(path.endsWith('/start'))running=true;
    return {running,streams:cameras};
  }
  if(path.startsWith('/api/perception')){
    if(path.endsWith('/stop'))detect=false;
    if(path.endsWith('/start'))detect=true;
    return {state:detect?'active':'off',object_model_configured:true,face_models_configured:true,
      sources:cameras.map(c=>c.id),observations:detect&&running?cameras.map(({id})=>({kind:'object',label:'box',source:id,confidence:.93,box:[52,28,108,82],frame_size:[160,100],stamp:Date.now()/1000})):[]};
  }
  if(path==='/robot-soundboard/')return {files:[]};
  if(path==='/robot-soundboard/settings')return {enabled:false,frequency:60,distance:2,courtesy:false};
  if(path==='/robot-assistant/')return {model:null,speaker:false};
  return undefined;
}
const server=await createServer({configFile:false,root:process.cwd(),envFile:false,
  resolve:{alias:{shared:fileURLToPath(new URL('../src/vendor/shared',import.meta.url))}},
  server:{host:'127.0.0.1',port:5194,strictPort:true,headers:{'Content-Security-Policy':"connect-src 'self' ws://127.0.0.1:5194 ws://127.0.0.1:9194"}},
  plugins:[react(),{
    name:'sim-only',
    transform(_,id){
      if(id.endsWith('/src/main.jsx'))return _.replaceAll('Robot connected','Simulator connected');
      if(id.endsWith('/src/connection.js'))return `export const localStretch=true,session={mode:"nav",nav:"${origin}",manual:"${origin}"},apiOrigin=()=>session.nav,manualOrigin=()=>session.manual,saveSettings=()=>{throw Error("Simulation only")};`},
    transformIndexHtml(html,ctx){
      if(new URL(ctx.originalUrl || ctx.path,origin).searchParams.has('rehearse'))
        return html.replace('/src/main.jsx','/tests/rehearse.jsx');
      return html.replace('<body>', '<body><div style="text-align:center;background:#ffdc80;color:#32260f;padding:7px;font:600 14px system-ui">Simulation only · <a href="/?rehearse">Classroom rehearsal</a></div>')},
    configureServer(s){s.middlewares.use(async(req,res,next)=>{
      const path=req.url.split('?')[0];
      if(!/^\/(api|robot-soundboard|robot-assistant)(\/|$)/.test(path))return next();
      let body='';for await(const chunk of req)body+=chunk;
      res.setHeader('Content-Type','application/json');
      try{
        const result=respond(path,JSON.parse(body||'{}'));
        if(result===undefined && req.method!=='GET'){
          res.statusCode=409;
          return res.end(JSON.stringify({error:'Action unavailable in simulation'}));
        }
        res.end(JSON.stringify(result??{}));
      }catch{res.statusCode=400;res.end('{}')}
    })}
  }]});
await server.listen();
console.log(origin);
