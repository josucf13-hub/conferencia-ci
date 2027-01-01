// A sessão acabou no meio do uso: o aviso fica em cima da tela, que continua montada com o que a pessoa já preencheu.
import { router, useGlobalSearchParams, usePathname } from 'expo-router';
import { Text, View } from 'react-native';

import { Botao } from './componentes';
import { botoes, Texto } from './pecas';
import { useSaiu, useSemSinal } from './sinal';
import { cor, letra } from './tema';

export function SessaoAcabou() {
  const tela = usePathname();
  const filtros = new URLSearchParams(useGlobalSearchParams() as Record<string, string>).toString();
  const saiu = useSaiu();
  const semSinal = useSemSinal();
  if (!saiu || semSinal || tela === '/entrar') return null; // sem sinal não dá para entrar, e o que está guardado segue aberto
  const entrar = () => router.push({ pathname: '/entrar', params: { volta: filtros ? `${tela}?${filtros}` : tela } });
  return (
    <View role="alert" style={{ backgroundColor: cor.erroFundo, borderBottomColor: cor.erro, borderBottomWidth: 3, gap: 8, padding: 16 }}>
      <Text style={{ color: cor.erro, fontFamily: letra.texto, fontSize: 18, fontWeight: '700' }}>Você saiu deste aparelho.</Text>
      <Texto>Entre de novo para continuar. O motivo mais comum é ter entrado em outro aparelho: o app fica aberto em um por vez.</Texto>
      <Botao e={botoes} texto="Entrar" acao={entrar} />
    </View>
  );
}
