// SPDX-License-Identifier: Apache-2.0
// Render local, texture-independent inspection sheets without a browser.
import {crc32, deflateSync} from "node:zlib";
import {readFile, writeFile} from "node:fs/promises";
import {join} from "node:path";
import {pathToFileURL} from "node:url";
import {loadModel, raster} from "../web/observe_mesh.mjs";
import {framedCameras} from "./hair_views.mjs";
import {observe, features} from "./reduction_views.mjs";

function chunk(type, data) {
  const result=Buffer.alloc(data.length+12);
  result.writeUInt32BE(data.length);
  result.write(type,4);
  data.copy(result,8);
  result.writeUInt32BE(crc32(result.subarray(4,-4)),result.length-4);
  return result;
}

function color(index) {
  return [67,149,211].map(k=>48+(k*index)%203);
}

export function sheet(tiles, n=640) {
  const width=n*tiles.length, stride=1+width*3, pixels=Buffer.alloc(stride*n);
  tiles.forEach(({model,camera,idsOnly},col)=>{
    const {ids,shade}=raster(model,camera,[],n);
    for(let i=0;i<ids.length;i++){
      const offset=Math.floor(i/n)*stride+1+3*(col*n+i%n);
      const rgb=!ids[i]?[43,48,63]:idsOnly?color(ids[i]):[shade[i],shade[i],shade[i]];
      pixels.set(rgb,offset);
    }
  });
  const header=Buffer.alloc(13);
  header.writeUInt32BE(width);
  header.writeUInt32BE(n,4);
  header[8]=8;
  header[9]=2;
  return Buffer.concat([Buffer.from("89504e470d0a1a0a","hex"),chunk("IHDR",header),
    chunk("IDAT",deflateSync(pixels)),chunk("IEND",Buffer.alloc(0))]);
}

async function inspect(file, dir) {
  const model=loadModel(await readFile(file));
  const {marks,pixels}=observe(model,[]);
  const stats=model.parts.map((part,i)=>{
    const {visible,bend,outline}=features(part,marks[i],pixels[i]);
    return {name:part.nodeName,rgb:color(i+1),visible,bend,outline,pixels:pixels[i]};
  });
  const cameras=framedCameras([model],[["front",0,0],["side",90,0],["back",180,0]]);
  for(const idsOnly of [false,true])
    await writeFile(join(dir,idsOnly?"ids.png":"shape.png"),sheet(cameras.map(camera=>({camera,model,idsOnly}))));
  await writeFile(join(dir,"views.json"),JSON.stringify(stats));
}

if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href)
  await inspect(...process.argv.slice(2));
