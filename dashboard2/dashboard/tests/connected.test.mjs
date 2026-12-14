import { test } from "node:test";
import assert from "node:assert/strict";
import { makeStretchReader, sendStretchCommand } from "../src/stretchPad.js";
import { routes, position, QuipMemory } from "../src/classroomRoute.js";
import { readFileSync, existsSync } from "node:fs";

function pad(keys=[], axes=[0,0,0,0]) {
  return {index:0,id:"fixture",mapping:"standard",connected:true,axes,
    buttons:Array.from({length:17},(_,i)=>({pressed:keys.includes(i),value:Number(keys.includes(i))}))};
}
function command(keys, axes) {
  const read=makeStretchReader();
  read(pad(),true);
  return read(pad([6,...keys],axes),true);
}
test("Stretch joint-space commands use the WebRTC remote argument order",()=>{
  const calls=[];
  const fake={driveBase:(...args)=>calls.push(["drive",...args]),setJointVelocity:(...args)=>calls.push(["joint",...args])};
  for(const [keys,axes,expected] of [
    [[],[0,-1,0,0],["drive",.12,0,0]],
    [[],[1,0,0,0],["drive",0,-.1,0]],
    [[4],undefined,["drive",0,0,.25]],
    [[5],undefined,["drive",0,0,-.25]],
    [[4,5],[0,0,1,0],["drive",0,0,-.25]],
    [[7],[.4,1,0,0],["drive",-.12,0,0]],
    [[12],undefined,["joint","lift_joint",.035]], [[13],undefined,["joint","lift_joint",-.035]],
    [[14],undefined,["joint","arm_joint",-.035]], [[15],undefined,["joint","arm_joint",.035]],
    [[],[0,0,1,0],["joint","wrist_yaw_joint",-.18]],
    [[],[0,0,0,-1],["joint","wrist_pitch_joint",-.18]],
    [[7,4],undefined,["joint","wrist_roll_joint",-.18]], [[7,5],undefined,["joint","wrist_roll_joint",.18]],
    [[0],undefined,["joint","gripper_joint",-.015]], [[1],undefined,["joint","gripper_joint",.015]]
  ]) {
    sendStretchCommand(fake,command(keys,axes));
    assert.deepEqual(calls.pop().map(v=>v===0?0:v),expected);
  }
  assert.equal(command([],[.1,.1,0,0]),null);
  assert.equal(command([12,14]),null);
  assert.equal(command([0,1]),null);
});
test("requires neutral arming after release, input faults, focus or permission loss",()=>{
  const read=makeStretchReader(), moving=pad([6,12]);
  for (const fault of [null,{...moving,connected:false},{...moving,index:1},{...moving,mapping:""},pad([6],[NaN,0,0,0]),pad([6],[]),pad([12]),false]){
    assert.equal(read(moving,true),null);
    assert.equal(read(pad(),true),null);
    assert.ok(read(moving,true));
    assert.equal(read(fault===false?moving:fault,fault!==false),null);
    assert.equal(read(moving,true),null);
  }
  read(pad(),true);
  assert.ok(read(moving,true));
  assert.equal(read(pad(),true),null);
});
test("classroom loop and inspection return to Front with a slow doorway",()=>{
  for(const points of [routes.hallway,routes.inspection]){
    const at=t=>position(points,t,routes.slow_start,routes.slow_end).point;
    assert.deepEqual(at(0),[747,279]);
    assert.ok(Math.hypot(at(1)[0]-747,at(1)[1]-279)<1e-8);
    if(points===routes.inspection) assert.deepEqual(at(.5),[760,317]);
    else {
      const speed=t=>Math.hypot(...at(t+.001).map((x,i)=>x-at(t)[i]));
      assert.ok(Math.abs(speed(.1)/speed(.8)-4)<.01);
    }
  }
});
test("rehearsal clips exist and rotate",()=>{
  const clips=JSON.parse(readFileSync(new URL("../stanley-clips.json",import.meta.url)));
  for (const category of ["patrol","warning","report"]) {
    const memory=new QuipMemory();
    const clip=memory.next(clips,category);
    assert.ok(clip);
    assert.ok(existsSync(new URL("../Stanley_quips/"+clip.file,import.meta.url)));
    assert.notEqual(memory.next(clips,category)?.file,clip.file);
  }
});
