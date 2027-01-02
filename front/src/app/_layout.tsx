import { Stack, usePathname } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';
import { KeyboardAvoidingView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Casca, useComLado } from '../casca';
import { useMarca } from '../marca';
import { cor, letra } from '../tema';
import { registrar, useToque } from '../notificacao';
import { RascunhosSemSinal } from '../sem-sinal';
import { DoPapel } from '../seletor-de-papel';
import { SO_NOTA, usePronto } from '../servidor';
import { SessaoAcabou } from '../sessao';
import { AceiteDosTermos, useTermos } from '../termos';

// No app da Nota (#126) estas telas não abrem nem por link. Tela nova do Frete entra aqui; o teste confere a pasta.
const DO_FRETE = ['entidade', ...['atribuir', 'avisos', 'cancelar', 'carga', 'contratos', 'despesas', 'entrega', 'externo', 'fretes', 'index', 'localizacao', 'minhas', 'motorista', 'motoristas', 'mural', 'ocorrencia', 'pagamentos', 'patrocinio', 'publicar', 'repasse', 'reputacao', 'resumo', 'viagem'].map((t) => `frete/${t}`)];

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
  const { top, bottom } = useSafeAreaInsets(); // câmera e barras do celular; na web é zero
  const comLado = useComLado(); // o menu do lado já traz a marca
  const marca = useMarca();
  const termos = useTermos();
  const falta = usePathname() === '/entrar' ? null : termos;
  const pronto = usePronto();
  useToque(pronto);
  useEffect(() => {
    if (pronto) registrar().catch(() => {}); // sem sinal, fica o endereço que o servidor já tem (#121)
  }, [pronto]);
  if (!pronto) return null;
  return (
    // As margens ficam fora do KeyboardAvoidingView, que troca o paddingBottom dele pela altura do teclado.
    <View style={[styles.tela, { paddingTop: top, paddingBottom: bottom }]}>
      <StatusBar style="auto" />
      <KeyboardAvoidingView behavior="padding" style={styles.tela}>
        {marca && !comLado ? (
          <Text role="note" style={styles.marca}>
            {marca}
          </Text>
        ) : null}
        {falta ? <AceiteDosTermos falta={falta} /> : null}
        <View style={falta ? styles.escondida : styles.tela}>
          <DoPapel />
          <SessaoAcabou />
          <RascunhosSemSinal />
          <Casca marca={marca}>
            <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: cor.fundo } }}>
              {SO_NOTA ? (
                <Stack.Protected guard={false} redirectTo="/entrar">
                  {DO_FRETE.map((tela) => <Stack.Screen key={tela} name={tela} />)}
                </Stack.Protected>
              ) : undefined}
            </Stack>
          </Casca>
        </View>
      </KeyboardAvoidingView>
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
