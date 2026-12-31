import { Stack } from 'expo-router';
import { useEffect } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { Casca, useComLado } from '../casca';
import { cor, letra } from '../tema';
import { RascunhosSemSinal } from '../sem-sinal';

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
  // No Simulado o servidor põe a marca no index.html (rota/web.py), e toda tela a mostra.
  const marca = (globalThis as { rota?: { marca?: string | null } }).rota?.marca;
  const comLado = useComLado(); // o menu do lado já traz a marca
  return (
    <View style={styles.tela}>
      {marca && !comLado ? (
        <Text accessibilityRole="alert" style={styles.marca}>
          {marca}
        </Text>
      ) : null}
      <RascunhosSemSinal />
      <Casca marca={marca}>
        <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: cor.fundo } }} />
      </Casca>
    </View>
  );
}

const styles = StyleSheet.create({
  tela: { flex: 1, backgroundColor: cor.fundo },
  marca: {
    backgroundColor: cor.erro,
    color: cor.sobreErro,
    fontFamily: letra.texto,
    fontWeight: '700',
    paddingVertical: 4,
    textAlign: 'center',
  },
});
