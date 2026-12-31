// A entrada do app instalado (#99): abre a tela Entrar no navegador do celular e volta com o login. Quem já entrou
// passa direto, mesmo sem sinal.
import { useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { StyleSheet, Text } from 'react-native';

import { chamar } from './api';
import { Botao } from './componentes';
import type { Props } from './entrar-no-app';
import { registrar } from './notificacao';
import { abrirLogin, concluirLogin, logado } from './servidor.native';
import { cor } from './tema';
import { porque } from './mensagem';

export function EntrarNoApp({ aoEntrar, aoSair }: Props) {
  // A volta do navegador também chega como link (bomtrecho://entrar?code=...), e só por ele se o app foi fechado.
  const { code, state } = useLocalSearchParams<{ code?: string; state?: string }>();
  const [erro, setErro] = useState('');
  const [ocupado, setOcupado] = useState(false);

  async function entrar(acao: () => Promise<void>) {
    setErro('');
    setOcupado(true);
    try {
      await acao();
    } catch (e) {
      setErro(porque(e));
    } finally {
      setOcupado(false);
    }
    if (!(await logado())) return;
    aoEntrar();
    registrar().catch(() => {}); // o celular passa a receber os avisos de quem entrou agora (#121)
    chamar('rota.nucleo.app_nativo.conta').then(
      ({ situacao }) => aoEntrar(situacao),
      async () => (await logado()) || aoSair(), // a sessão terminou; sem sinal, segue com o que está no aparelho
    );
  }

  useEffect(() => {
    entrar(async () => {
      if (code && state) await concluirLogin(code, state);
    });
  }, [code, state]);

  return (
    <>
      <Text style={estilos.texto}>O login abre no navegador do celular. Depois do código, toque em Voltar ao app.</Text>
      {!!erro && (
        <Text role="alert" style={[estilos.texto, estilos.erro]}>
          {erro}
        </Text>
      )}
      <Botao e={estilos} texto="Entrar" acao={() => entrar(abrirLogin)} ocupado={ocupado} />
    </>
  );
}

const estilos = StyleSheet.create({
  texto: { maxWidth: 360, fontSize: 15, color: cor.tinta, marginBottom: 12, textAlign: 'center' },
  erro: { color: cor.erro },
  botao: { width: '100%', maxWidth: 360, backgroundColor: cor.acao, borderRadius: 8, padding: 14, alignItems: 'center' },
  ocupado: { opacity: 0.6 },
  textoBotao: { color: cor.sobreAcao, fontSize: 18, fontWeight: '600' },
});
