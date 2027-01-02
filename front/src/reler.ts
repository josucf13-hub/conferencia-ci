// As telas do Frete leem de novo ao voltar para elas e quando o sinal volta: a outra pessoa pode ter mudado o que está aqui.
import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef } from 'react';

import { aoVoltarOSinal } from './sinal';

/** `ler` troca só os dados: o que a pessoa está digitando fica em outro estado. Precisa ser estável (useCallback). */
export function useAoVoltar(ler: () => unknown) {
  useFocusEffect(useCallback(() => {
    void ler();
    return aoVoltarOSinal(() => void ler());
  }, [ler]));
}

/** Só na volta (da tela ou do sinal), para quem já lê ao abrir por um efeito próprio: a leitura vem por fora do `ocupado`, e nenhum botão pisca. */
export function useNaVolta(ler: () => unknown) {
  const atual = useRef(ler);
  const abriu = useRef(false);
  useEffect(() => void (atual.current = ler), [ler]);
  useFocusEffect(useCallback(() => {
    if (abriu.current) void atual.current();
    abriu.current = true;
    return aoVoltarOSinal(() => void atual.current());
  }, []));
}
