// npm test (de apps/mobile): quando o aviso de servidor fora do ar aparece.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { servidorForaDoAr } from '../src/lib/servidor.ts';

/** Cada resposta é um status HTTP ou null (sem resposta). */
function falso(respostas) {
  let n = 0;
  const buscar = async () => {
    const s = respostas[n++];
    if (s === null) throw new TypeError('Failed to fetch');
    return { status: s };
  };
  return { opcoes: { esperaMs: 0, buscar }, chamadas: () => n };
}

test('só avisa depois de três falhas seguidas', async () => {
  const f = falso([null, 502, null]);
  assert.equal(await servidorForaDoAr('http://x', f.opcoes), true);
  assert.equal(f.chamadas(), 3);
});

test('um soluço não vira aviso', async () => {
  const f = falso([null, 200]);
  assert.equal(await servidorForaDoAr('http://x', f.opcoes), false);
  assert.equal(f.chamadas(), 2);
});

test('servidor que responde está no ar, mesmo recusando', async () => {
  assert.equal(await servidorForaDoAr('http://x', falso([429]).opcoes), false);
});
