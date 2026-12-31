import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { Aviso, botoes, Coluna, Duas, e, Lista, Marcar, Placa, Tela, Texto, Titulo } from '../pecas';
import { data } from '../formatos';
import { Icone } from '../icone';
import { cor } from '../tema';

import { buscar, comCsrf } from '../api';
import { Botao } from '../componentes';
import { porque, recusaDoServidor } from '../mensagem';

type Chamado = { ticket: string; assunto: string; tipo: string; prazo: string | null; situacao: string };
type Detalhe = Chamado & { respostas: string[] };

// shortcut: cópia do chamar() de entrar.tsx; vira um módulo comum quando a terceira tela precisar.
async function chamar(metodo: string, corpo: Record<string, string> = {}) {
  const resposta = await buscar(`/api/method/rota.nucleo.chamado.${metodo}`, {
    method: 'POST',
    headers: comCsrf({ 'Content-Type': 'application/json', Accept: 'application/json' }),
    body: JSON.stringify(corpo),
  });
  const dados = await resposta.json().catch(() => ({}));
  if (resposta.ok) return dados.message;
  throw recusaDoServidor(dados);
}


export default function Chamados() {
  const [chamados, setChamados] = useState<Chamado[]>();
  const [texto, setTexto] = useState('');
  const [titular, setTitular] = useState(false);
  const [aberto, setAberto] = useState<Detalhe | null>(null);
  const [aviso, setAviso] = useState('');
  const [erro, setErro] = useState('');

  async function agir(acao: () => Promise<void>) {
    setErro('');
    try {
      await acao();
    } catch (e) {
      setErro(porque(e));
    }
  }

  const carregar = () => agir(async () => setChamados(await chamar('meus')));
  useEffect(() => {
    carregar();
  }, []);

  const abrir = () =>
    agir(async () => {
      const r = await chamar('abrir', { texto, tipo: titular ? 'Titular de dados' : 'Suporte' });
      setAviso(
        r.prazo
          ? `Pedido ${r.ticket} aberto. A resposta sai até ${data(r.prazo)}.`
          : `Chamado ${r.ticket} aberto. A equipe responde por aqui.`,
      );
      setTexto('');
      setTitular(false);
      setChamados(await chamar('meus'));
    });

  const ver = (ticket: string) => agir(async () => setAberto(await chamar('ver', { ticket })));

  const lista = Boolean(chamados?.length || aberto);
  return (
    // Sem chamados, o formulário sozinho fica na largura de leitura em vez de ocupar a tela inteira do computador.
    <Tela estreita={!lista}>
      <Titulo>Ajuda</Titulo>
      <Duas>
        <Coluna>
          <Placa titulo="Abrir chamado">
            {/* Rótulo à vista em cima do campo, e a orientação logo abaixo dele. */}
            <View style={botoes.campo}>
              <Text style={botoes.rotulo}>O que aconteceu?</Text>
              <Texto apoio>Não escreva CPF nem chave da nota. Diga o que aconteceu e em qual Nota.</Texto>
              <TextInput
                aria-label="O que aconteceu?"
                value={texto}
                onChangeText={setTexto}
                multiline
                style={[botoes.entrada, estilos.caixa]}
              />
            </View>
            <Marcar texto="É um pedido sobre os meus dados (LGPD). A resposta sai em até 15 dias." marcado={titular} mudar={setTitular} />
            <Botao e={botoes} texto="Abrir chamado" acao={abrir} />
            <Aviso texto={aviso} tom="ok" />
            <Aviso texto={erro} />
          </Placa>
        </Coluna>
        {lista ? (
          <Coluna estreita>
            <Placa titulo="Seus chamados">
              <Lista>
                {(chamados ?? []).map((c) => (
                  <Pressable key={c.ticket} role="button" onPress={() => ver(c.ticket)} style={estilos.linha}>
                    <Text style={[e.texto, e.encolhe, aberto?.ticket === c.ticket && e.forte]}>
                      {c.situacao}: {c.assunto}
                      {c.prazo ? ` (resposta até ${data(c.prazo)})` : ''}
                    </Text>
                    <Icone nome="chevron-right" cor={cor.tinta2} />
                  </Pressable>
                ))}
              </Lista>
              {aberto && (
                <View style={[e.pilha, estilos.resposta]}>
                  <Text role="heading" aria-level={3} style={e.forte}>
                    Chamado {aberto.ticket}, {aberto.situacao.toLowerCase()}
                  </Text>
                  {aberto.respostas.length ? (
                    aberto.respostas.map((r, i) => <Texto key={i}>Equipe: {r}</Texto>)
                  ) : (
                    <Texto>Ainda sem resposta da equipe.</Texto>
                  )}
                </View>
              )}
            </Placa>
          </Coluna>
        ) : null}
      </Duas>
    </Tela>
  );
}

const estilos = StyleSheet.create({
  caixa: { minHeight: 120, textAlignVertical: 'top' },
  linha: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 48 },
  resposta: { borderTopWidth: 1, borderTopColor: cor.linha, paddingTop: 14, gap: 8 },
});
