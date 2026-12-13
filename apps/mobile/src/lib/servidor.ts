/**
 * A API está fora do ar de verdade? Só depois de `tentativas` falhas seguidas, para um soluço de rede
 * não virar aviso. Sem internet no aparelho a resposta é false: o problema não é o servidor.
 */
export async function servidorForaDoAr(
  url: string,
  { tentativas = 3, esperaMs = 8000, buscar = fetch as (u: string, o?: RequestInit) => Promise<{ status: number }> } = {}
): Promise<boolean> {
  for (let i = 0; i < tentativas; i++) {
    if (i > 0) await new Promise((r) => setTimeout(r, esperaMs));
    // ponytail: só a web informa onLine; no celular sem internet o aviso aparece até a conexão voltar.
    if (globalThis.navigator?.onLine === false) return false;
    try {
      const r = await buscar(`${url}/health`, { signal: AbortSignal.timeout(10000) });
      if (r.status < 500) return false;
    } catch {
      // sem resposta: conta como falha
    }
  }
  return true;
}
