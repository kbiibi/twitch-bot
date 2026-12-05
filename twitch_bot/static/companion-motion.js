"use strict";
(function(root,factory){
  const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;
  if(root)root.CompanionMotion=api;
})(typeof window!=='undefined'?window:globalThis,()=>{
  const clamp=(value,min,max)=>Math.max(min,Math.min(max,value));
  function limits(sprites,width,height,size=1,margin=4){
    const rectangles=[{left:0,top:0,right:108*size,bottom:114*size}];
    for(const s of sprites.filter(Boolean)){
      const left=Math.round((54-s.center[0])*size),top=Math.round((57-s.center[1])*size);
      rectangles.push({left,top,right:left+s.width*size,bottom:top+s.height*size});
    }
    const extent={left:Math.min(...rectangles.map(r=>r.left)),top:Math.min(...rectangles.map(r=>r.top)),
      right:Math.max(...rectangles.map(r=>r.right)),bottom:Math.max(...rectangles.map(r=>r.bottom))};
    let left=margin-extent.left,right=width-margin-extent.right,top=margin-extent.top,bottom=height-margin-extent.bottom;
    // A tiny viewport may not fit the native sprite. Keep one stable interval,
    // rather than alternating between contradictory minimum and maximum bounds.
    if(right<left)left=right=Math.round((width-extent.right-extent.left)/2);
    if(bottom<top)top=bottom=Math.round((height-extent.bottom-extent.top)/2);
    return {left,right,top,bottom};
  }
  function advance(state,seconds,rect,pointer=null,size=1){
    let {x,y,vx,vy}=state,escapeX=state.escapeX||0,escapeY=state.escapeY||0;
    x=clamp(x,rect.left,rect.right);y=clamp(y,rect.top,rect.bottom);
    const dt=clamp(Number.isFinite(seconds)?seconds:0,0,.05);
    const near=pointer&&Math.hypot(x+54*size-pointer.x,y+57*size-pointer.y)<100*size;
    if(near){
      const desiredX=x+54*size<pointer.x?-1:1,desiredY=y+57*size<pointer.y?-1:1;
      if(escapeX===desiredX)escapeX=0;if(escapeY===desiredY)escapeY=0;
      const bufferX=Math.min(24*size,(rect.right-rect.left)/4),bufferY=Math.min(24*size,(rect.bottom-rect.top)/4);
      if(vx&&!escapeX){if(desiredX<0&&x<=rect.left+bufferX)escapeX=1;else if(desiredX>0&&x>=rect.right-bufferX)escapeX=-1;}
      if(vy&&!escapeY){if(desiredY<0&&y<=rect.top+bufferY)escapeY=1;else if(desiredY>0&&y>=rect.bottom-bufferY)escapeY=-1;}
      if(vx)vx=Math.abs(vx)*(escapeX||desiredX);if(vy)vy=Math.abs(vy)*(escapeY||desiredY);
    }else{escapeX=0;escapeY=0;}
    function axis(position,velocity,min,max){
      if(max<=min)return {position:min,velocity:0,hit:false};
      let next=position+velocity*dt,hit=false;
      if(next<min){next=min+(min-next);velocity=Math.abs(velocity);hit=true;}
      else if(next>max){next=max-(next-max);velocity=-Math.abs(velocity);hit=true;}
      return {position:clamp(next,min,max),velocity,hit};
    }
    const horizontal=axis(x,vx,rect.left,rect.right),vertical=axis(y,vy,rect.top,rect.bottom);
    if(near&&horizontal.hit)escapeX=Math.sign(horizontal.velocity);
    if(near&&vertical.hit)escapeY=Math.sign(vertical.velocity);
    return {x:horizontal.position,y:vertical.position,vx:horizontal.velocity,vy:vertical.velocity,escapeX,escapeY};
  }
  function fitScale(sprites,width,height,requested){
    if(requested!==2)return 1;
    const r=limits(sprites,width,height,2);
    return r.right-r.left>=24&&r.bottom-r.top>=24?2:1;
  }
  return {limits,advance,fitScale};
});
