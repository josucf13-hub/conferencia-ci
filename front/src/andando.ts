// O caminhão andando, para o Início (docs/telas.md): aí a tela mostra só a placa da próxima Parada, com o Ouvir.
import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';

import { acompanhar } from './onde-estou';
import type { Leitura } from './ponto';
import { ANDANDO } from './viagem';

/** Lê a posição enquanto `segue` e a tela está na frente, e só com a permissão já dada: nunca pede. */
export function useAndando(segue: boolean) {
  const [aqui, setAqui] = useState<Leitura>();
  useFocusEffect(useCallback(() => {
    if (!segue) return;
    let parar: (() => void) | undefined;
    let vivo = true;
    acompanhar((l) => vivo && setAqui(l)).then((p) => (vivo ? (parar = p) : p()), () => {});
    return () => {
      vivo = false;
      parar?.();
      setAqui(undefined); // a velocidade de antes não vale na volta
    };
  }, [segue]));
  return { aqui, andando: (aqui?.velocidade ?? 0) > ANDANDO };
}
