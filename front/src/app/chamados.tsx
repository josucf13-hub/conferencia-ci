import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { Aviso, botoes, Coluna, comQuebra, Duas, e, LinhaLink, Lista, Marcar, Placa, Tela, Texto, Titulo, useLargo, Voltar } from '../pecas';
import { data, dataHora } from '../formatos';
import { Icone } from '../icone';
import { cor } from '../tema';

import { Anexos, type Anexo } from '../anexos';
import { buscar, comCsrf } from '../api';
import { Osso } from '../carregando';
import { Botao } from '../componentes';
import { Falar } from '../falar';
import { porque, recusaDoServidor } from '../mensagem';
import { Suporte } from '../suporte';

// Só os antigos têm `ticket`: os de agora vão por e-mail, e a resposta chega no e-mail da pessoa.
type Chamado = { name: string; ticket: string | null; assunto: string; tipo: string; prazo: string | null; enviado_em: string };
type Meus = { email: string | null; chamados: Chamado[] };
type Detalhe = { ticket: string; situacao: string; respostas: string[] };

// shortcut: cópia do chamar() de entrar.tsx; vira um módulo comum quando a terceira tela precisar.
async function chamar(metodo: string, corpo?: Record<string, unknown>) {
  const resposta = await buscar(`/api/method/rota.nucleo.chamado.${metodo}`, {
    method: corpo ? 'POST' : 'GET',
    headers: comCsrf({ 'Content-Type': 'application/json', Accept: 'application/json' }),
    body: corpo && JSON.stringify(corpo),
  });
  const dados = await resposta.json().catch(() => ({}));
  if (resposta.ok) return dados.message;
  if (resposta.status === 429) throw new Error('Você já enviou muitos chamados. Espere uma hora ou mande um e-mail.');
  throw recusaDoServidor(dados);
}


export default function Chamados() {
  const [meus, setMeus] = useState<Meus>();
  const [pedido, setPedido] = useState(() => crypto.randomUUID()); // o mesmo até o texto ou um anexo mudar: tocar de novo não abre dois
  const [enviando, setEnviando] = useState(false);
  const [texto, setTexto] = useState('');
  const [anexos, setAnexos] = useState<Anexo[]>([]);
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

  const carregar = () => agir(async () => setMeus(await chamar('meus')));
  useEffect(() => {
    carregar();
  }, []);

  const abrir = async () => {
    setAviso('');
    setEnviando(true);
    await agir(async () => {
      const r = await chamar('abrir', { texto, tipo: titular ? 'Titular de dados' : 'Suporte', pedido, anexos_secret: anexos.map((a) => a.base64) });
      setAviso(r.prazo ? `Pedido recebido, não precisa repetir. A confirmação e a resposta chegam no e-mail ${r.email}. Prazo: até ${data(r.prazo)}.` : `Chamado recebido, não precisa repetir. A confirmação e a resposta chegam no e-mail ${r.email}. Respondemos em até 5 dias corridos.`);
      setTexto('');
      setAnexos([]);
      setTitular(false);
      setPedido(crypto.randomUUID());
      setMeus(await chamar('meus'));
    });
    setEnviando(false);
  };
  const mudar = (acao: () => void) => (acao(), setPedido(crypto.randomUUID()));

  const ver = (ticket: string) => agir(async () => setAberto(await chamar('ver', { ticket })));

  const largo = useLargo();
  const lista = Boolean(meus?.chamados.length);
  const semEmail = Boolean(meus && !meus.email);
  return (
    <Tela>
      <Voltar href="/eu" texto="Eu" />
      <Titulo>Ajuda</Titulo>
      <Duas>
        <Coluna>
          <Placa titulo="Abrir chamado">
            {/* Rótulo à vista em cima do campo, e a orientação logo abaixo dele. */}
            <View style={botoes.campo}>
              <Text style={botoes.rotulo}>O que aconteceu?</Text>
              <Texto apoio>Não escreva CPF nem chave da nota. Diga o que aconteceu e em qual Nota.</Texto>
              <Falar temTexto={!!texto} parado={enviando} aoOuvir={(fala) => mudar(() => setTexto((t) => [t.trimEnd(), fala].filter(Boolean).join(' ')))}>
                <TextInput
                  aria-label="O que aconteceu?"
                  value={texto}
                  onChangeText={(t) => mudar(() => setTexto(t))}
                  multiline
                  style={[botoes.entrada, estilos.caixa]}
                />
              </Falar>
            </View>
            <Anexos anexos={anexos} mudar={(trocar) => mudar(() => setAnexos(trocar))} parado={enviando} />
            <Marcar texto="É um pedido sobre os meus dados (LGPD). A resposta sai em até 15 dias." marcado={titular} mudar={(v) => mudar(() => setTitular(v))} />
            {semEmail ? <Aviso tom="aviso" titulo="Falta o seu e-mail" texto="A resposta chega por e-mail, e a sua conta está sem um. Cadastre o e-mail antes de enviar." /> : null}
            {meus?.email ? <Texto>A resposta chega em {comQuebra(meus.email)}</Texto> : !meus && !erro ? <Osso a={largo ? 26 : 52} l="80%" /> : null}
            <Texto apoio>O seu nome, o seu e-mail, este texto e os arquivos vão para o nosso sistema de atendimento.</Texto>
            <Botao e={botoes} texto="Abrir chamado" acao={abrir} ocupado={enviando || semEmail} />
            <Aviso texto={aviso} tom="ok" />
            <Aviso texto={erro} />
          </Placa>
        </Coluna>
        <Coluna estreita>
          <Suporte titulo="Outros contatos" />
          {lista ? (
            <Placa titulo="Seus chamados">
              <Lista>
                {meus!.chamados.map((c) => {
                  const texto = (
                    <View style={e.encolhe}>
                      <Text style={[e.texto, aberto && aberto.ticket === c.ticket && e.forte]}>{c.assunto}</Text>
                      <Texto apoio>
                        Enviado em {dataHora(c.enviado_em)}
                        {c.prazo ? `. Resposta até ${data(c.prazo)}` : ''}
                      </Texto>
                    </View>
                  );
                  return c.ticket ? (
                    <Pressable key={c.name} role="button" onPress={() => ver(c.ticket!)} style={estilos.linha}>
                      {texto}
                      <Icone nome="chevron-right" cor={cor.tinta2} />
                    </Pressable>
                  ) : (
                    <View key={c.name} style={estilos.linha}>{texto}</View>
                  );
                })}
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
          ) : null}
          <Placa titulo={semEmail ? 'Cadastrar o e-mail' : 'Trocar o e-mail'}>
            <Texto>Saia do app e entre de novo com o seu CPF. Na tela do código, toque em “Perdi esse e-mail ou ele não é meu”.</Texto>
            <Texto apoio>O app pede o certificado A1 para saber que é você.</Texto>
            <LinhaLink icone="log-out" titulo="Sair do app" href="/eu?sair=1" />
          </Placa>
        </Coluna>
      </Duas>
    </Tela>
  );
}

const estilos = StyleSheet.create({
  caixa: { minHeight: 120, textAlignVertical: 'top' },
  linha: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 48, paddingVertical: 8 },
  resposta: { borderTopWidth: 1, borderTopColor: cor.linha, paddingTop: 14, gap: 8 },
});
