// Engine + protocol tests. Runs inside the built page (run_all.py evaluates it with E and P from window.__NC).
const out = []; let fails = 0;
const ok = (c, m) => { if (!c){ fails++; out.push('FAIL ' + m); } };
const id = (cl, v) => 'roygbp'.indexOf(cl) * 10 + v - 1;
const B = (cards, L, fog, av) => E.best(cards, L || 3, !!fog, av || []);
// formations exact
let r = B([id('g',7), id('g',8), id('g',9)]); ok(r.r === 4 && r.s === 24, 'spearhead ' + JSON.stringify(r));
r = B([id('g',7), id('r',7), id('b',7)]); ok(r.r === 3 && r.s === 21, 'band');
r = B([id('g',1), id('g',5), id('g',9)]); ok(r.r === 2 && r.s === 15, 'clan');
r = B([id('g',4), id('r',5), id('b',6)]); ok(r.r === 1 && r.s === 15, 'run');
r = B([id('g',4), id('r',9), id('b',6)]); ok(r.r === 0 && r.s === 19, 'rabble');
r = B([id('g',8), id('g',9), 60]); ok(r.r === 4 && r.s === 27, 'leader spearhead 8-9-10 ' + JSON.stringify(r));
r = B([id('g',2), id('g',3), 63]); ok(r.r === 4 && r.s === 6, 'shield 1-2-3 ' + JSON.stringify(r));
r = B([id('g',7), id('g',9), 62]); ok(r.r === 4 && r.s === 24, 'riders 7-8-9');
r = B([id('g',9), id('r',9), 62]); ok(r.r === 0 || r.r === 1 || r.r===2 , 'riders cannot be 9: ' + JSON.stringify(r));
r = B([id('g',8), id('r',8), 62]); ok(r.r === 3 && r.s === 24, 'riders band 8');
r = B([60, 62, 63]); ok(r.r === 2 && r.s === 21, 'king + riders(8) + shield(<=3) make a clan of 21: ' + JSON.stringify(r));
r = B([id('g',9), id('r',9), id('b',9)], 3, true); ok(r.r === 0 && r.s === 27, 'fog sums');
r = B([id('g',7), id('g',8), id('g',9), id('g',10)], 4); ok(r.r === 4 && r.s === 34, 'bog 4 spearhead');
// potential
r = B([id('g',7)], 3, false, [id('g',8), id('g',9)]); ok(r.r === 4 && r.s === 24, 'potential spearhead');
r = B([id('g',7)], 3, false, [id('r',2)]); ok(r.r === -1, 'cannot complete with 1 card avail: ' + JSON.stringify(r));
r = B([id('g',7)], 3, false, [id('r',2), id('b',3)]); ok(r.r === 0 && r.s === 12, 'potential rabble');
r = B([], 3, false, [id('r',2), id('b',3), id('b',4)]); ok(r.r === 1 && r.s === 9, 'potential run from empty');
// claim proof: A has spearhead 8-9-10 green; B side empty -> provable? B could make spearhead 8-9-10 in other clan (sum 27) equals -> A completed first -> claim OK
let S = E.newGame({gid:'abcde'});
S.flags[0].A = [id('g',8), id('g',9), id('g',10)]; S.flags[0].done.A = 1;
let ck = E.claimCheck(S, 0, 'A'); ok(ck.ok && ck.why === 'proof', 'top spearhead provable ' + JSON.stringify(ck));
S.flags[0].A = [id('g',3), id('g',4), id('g',5)];
ck = E.claimCheck(S, 0, 'A'); ok(!ck.ok, 'low spearhead not provable');
// random games
let games = 0, moves = 0, wins = {five:0, three:0, stuck:0}, tactics = {};
for (let g = 0; g < 120; g++){
  let S = E.newGame({gid:'g' + g}); let seed = g * 7919 + 1; const rnd = () => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x7fffffff; };
  for (let k = 0; k < 600 && S.phase !== 'over'; k++){
    const L = E.legal(S); if (!L.length){ ok(false, 'no legal moves g' + g + ' phase ' + S.phase + ' hand ' + S.hand[S.turn]); break; }
    let m = L[Math.floor(rnd() * L.length)];
    if (rnd() < 0.04 && E.canUndo(S)) m = {type:'undo'};
    const N = E.apply(S, m); moves++;
    if (m.type !== 'play' && m.type !== 'draw') tactics[m.type] = (tactics[m.type] || 0) + 1;
    // invariants
    const all = [].concat(N.deck, N.tdeck, N.hand.A, N.hand.B, N.disc); N.flags.forEach(F => { all.push(...F.A, ...F.B, ...F.env.map(e => e.c)); });
    if (all.length !== 70 || new Set(all).size !== 70){ ok(false, 'card conservation g' + g + ' after ' + JSON.stringify(m) + ' n=' + all.length); break; }
    N.flags.forEach((F, f) => { if (F.A.length > E.capOf(F) || F.B.length > E.capOf(F)) ok(false, 'overfull g' + g); });
    if (N.phase === 'play' && N.hand[N.turn].length > 7) ok(false, 'hand >7: ' + N.hand[N.turn].length + ' g' + g);
    if (Math.abs(N.tplayed.A - N.tplayed.B) > 1) ok(false, 'tactic rule broken');
    S = N;
  }
  ok(S.phase === 'over', 'game ' + g + ' ended'); if (S.winner) wins[S.winner.how]++; games++;
  if (S.winner && S.winner.how !== 'stuck'){ const w = E.winCheck(S); ok(w && w.who === S.winner.who, 'winner consistent'); }
}
out.push('games ' + games + ' moves ' + moves + ' wins ' + JSON.stringify(wins) + ' tactics ' + JSON.stringify(tactics));
// determinism
const play = gid => { let S = E.newGame({gid}); let seed = 5; const rnd = () => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x7fffffff; }; const codes = []; for (let k = 0; k < 200 && S.phase !== 'over'; k++){ const L = E.legal(S); S = E.apply(S, L[Math.floor(rnd() * L.length)]); } return JSON.stringify(S.flags) + S.rng; };
ok(play('zzzzz') === play('zzzzz'), 'deterministic');

// protocol: every move code round-trips, every message fits in 16 chars, replay of the move list reproduces the state
for (let g = 0; g < 40; g++){
  const G = {gid:('p' + g + 'xxxx').slice(0, 5), names:{A:'Annabell', B:'Bartholo'}, hostSeat:'A', created:1, moves:[]};
  let S = E.newGame({gid:G.gid, a:G.names.A, b:G.names.B, created:1}); let seed = g + 99; const rnd = () => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x7fffffff; };
  for (let k = 0; k < 600 && S.phase !== 'over'; k++){
    const L = E.legal(S); let m = L[Math.floor(rnd() * L.length)]; if (rnd() < 0.05 && E.canUndo(S)) m = {type:'undo', by:E.actor(S)};
    const code = P.encode(S, m); if (code.length > 4 || code.length < 1){ ok(false, 'move code length ' + code); break; }
    const back = P.decode(S, code); if (P.encode(S, back) !== code){ ok(false, 'decode/encode mismatch ' + code); break; }
    S = E.apply(S, back); G.moves.push(code);
    const msg = P.msgM(G, G.moves.length - 1, P.check(S)); if (msg.length > 16){ ok(false, 'message too long ' + msg); break; }
    const pm = P.parse(msg); if (!pm || pm.code !== code || pm.i !== G.moves.length - 1 || pm.chk !== P.check(S)){ ok(false, 'parse ' + msg + ' ' + JSON.stringify(pm)); break; }
  }
  ok(P.stateHash(P.replay(G)) === P.stateHash(S), 'replay reproduces game ' + g);
  for (const msg of [P.msgN(G), P.msgJ(G), P.msgX(G, 'A'), P.msgY(G, 'B'), P.msgR(G, 37), P.msgA(G, 'B', 'abcdefghi'), P.msgA(G, 'A')]){
    ok(msg.length <= 16 && P.parse(msg), 'control message ok ' + msg);
  }
}
ok(P.parse('Mzzzzz') === null && P.parse('hello world') === null && P.parse('Q12345abc') === null, 'junk rejected');
out.push(fails ? fails + ' FAILURES' : 'ALL OK');
return {fails, text: out.join('\n')};
