import { Stack, usePathname } from 'expo-router';
import { useEffect } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { Casca, useComLado } from '../casca';
import { useMarca } from '../marca';
import { cor, letra } from '../tema';
import { RascunhosSemSinal } from '../sem-sinal';
import { SessaoAcabou } from '../sessao';
import { AceiteDosTermos, useTermos } from '../termos';

export default function Layout() {
  // O service worker guarda no aparelho os PDF baixados (public/sw.js).
  useEffect(() => {
    globalThis.navigator?.serviceWorker?.register('/emissor/sw.js', { scope: '/emissor/' }).catch(() => {});
  }, []);
  // O botão voltar pode devolver a página congelada de antes do Sair, com os dados de quem saiu: ela recarrega.
  useEffect(() => {
    const voltou = (evento: PageTransitionEvent) => evento.persisted && globalThis.location.reload();
    globalThis.addEventListener?.('pageshow', voltou);
    return () => globalThis.removeEventListener?.('pageshow', voltou);
  }, []);
  const marca = useMarca();
  const termos = useTermos();
  const falta = usePathname() === '/entrar' ? null : termos;
  const comLado = useComLado(); // o menu do lado já traz a marca
  return (
    <View style={styles.tela}>
      {marca && !comLado ? (
        <Text role="note" style={styles.marca}>
          {marca}
        </Text>
      ) : null}
      {falta ? <AceiteDosTermos falta={falta} /> : null}
      <View style={falta ? styles.escondida : styles.tela}>
        <SessaoAcabou />
        <RascunhosSemSinal />
        <Casca marca={marca}>
          <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: cor.fundo } }} />
        </Casca>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  tela: { flex: 1, backgroundColor: cor.fundo },
  escondida: { display: 'none' },
  marca: {
    // Âmbar, a cor de estado: vermelho é só de recusa, e a faixa fica em toda tela.
    backgroundColor: cor.avisoFundo,
    color: cor.aviso,
    fontFamily: letra.texto,
    fontWeight: '700',
    paddingVertical: 4,
    textAlign: 'center',
  },
});
