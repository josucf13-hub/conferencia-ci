// O aviso de que o aparelho ganhou ou perdeu a rede, no app instalado (#99); devolve como parar.
import { addNetworkStateListener } from 'expo-network';

export function aoMudarARede(f: (tem: boolean) => void) {
  const ouvinte = addNetworkStateListener(({ isConnected }) => {
    if (isConnected !== undefined) f(isConnected);
  });
  return () => ouvinte.remove();
}
