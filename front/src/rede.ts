// O aviso de que o aparelho ganhou ou perdeu a rede; devolve como parar. No app instalado: rede.native.ts.
export function aoMudarARede(f: (tem: boolean) => void) {
  const veio = () => f(true);
  const foi = () => f(false);
  globalThis.addEventListener?.('online', veio);
  globalThis.addEventListener?.('offline', foi);
  return () => {
    globalThis.removeEventListener?.('online', veio);
    globalThis.removeEventListener?.('offline', foi);
  };
}
