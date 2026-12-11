// Usage: node clip_lhasa.cjs metadata.json tile.zst output.json
const fs=require('node:fs'), zlib=require('node:zlib'), crypto=require('node:crypto')
const [metaPath,tilePath,dest]=process.argv.slice(2)
const m=JSON.parse(fs.readFileSync(metaPath,'utf8')), src=fs.readFileSync(tilePath)
const bytes=zlib.zstdDecompressSync(src), tr=m.transform
if(m.predictor!==1||m.bits_per_sample!==64||bytes.length!==m.tile_width*m.tile_height*8)throw Error('Unsupported raster')
const cells={}
for(let r=Math.floor((25.54-tr[7])/tr[5]);r<=Math.floor((25.62-tr[7])/tr[5]);r++){
  for(let c=Math.floor((91.84-tr[3])/tr[0]);c<=Math.floor((91.93-tr[3])/tr[0]);c++){
    const rr=r-m.tile_xy[1]*m.tile_height, cc=c-m.tile_xy[0]*m.tile_width
    if(rr<0||cc<0||rr>=m.tile_height||cc>=m.tile_width)throw Error('Outside source tile')
    const v=bytes.readDoubleLE(8*(rr*m.tile_width+cc))
    cells[r+','+c]=Number.isFinite(v)&&v>=0&&v<=1?v:null
  }
}
fs.writeFileSync(dest,JSON.stringify({source:m.url,date:'2026-11-04',tile_sha256:crypto.createHash('sha256').update(src).digest('hex'),
  transform:tr,cells}))
