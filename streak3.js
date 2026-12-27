(function(){
const D=window.STREAK3,u=document.getElementById('u'),t=document.getElementById('t'),sm=document.getElementById('sum');
if(!D||!D.rows){return}
u.textContent=D.updated+' KST 갱신'+(D.live===false?' · 시총 조회 실패로 고정 목록 사용':'');
const names=k=>D.rows.filter(r=>r.signal===k).map(r=>r.s).join(', ')||'없음';
if(sm)sm.innerHTML='<div class="box buy">매수 신호<b>'+names('매수')+'</b></div><div class="box sell">매도 신호<b>'+names('매도')+'</b></div>';
t.innerHTML='<tr><th>순위</th><th>종목</th><th>판단</th><th>시총($T)</th><th>기준일</th><th>최근 4일 종가</th></tr>'+D.rows.map((r,i)=>
'<tr><td>'+(i+1)+'</td><td><b>'+r.s+'</b></td><td class="'+(r.signal==='매수'?'b':r.signal==='매도'?'s':'')+'">'+r.signal+'</td><td>'+(r.cap??'-')+'</td><td>'+r.date+'</td><td>'+(r.closes.join(' → ')||'-')+'</td></tr>').join('');
})();
