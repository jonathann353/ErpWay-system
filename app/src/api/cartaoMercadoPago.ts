// Tokenizacao do cartao direto do aparelho para o Mercado Pago.
//
// O numero, a validade e o CVV saem daqui somente para
// api.mercadopago.com, com a Public Key da academia. Para o
// servidor do WayGym vai apenas o token de uso unico (mais
// bandeira/emissor/final), igual ao CardForm da tela web.

export interface DadosCartao {
  numero: string;
  validade: string; // MM/AA
  cvv: string;
  titular: string;
  cpf: string;
}

export interface CartaoTokenizado {
  card_token_id: string;
  payment_method_id: string;
  issuer_id: string;
  cartao_final: string;
}

function somenteDigitos(texto: string): string {
  return texto.replace(/\D/g, '');
}

export function formatarNumeroCartao(texto: string): string {
  return somenteDigitos(texto)
    .slice(0, 19)
    .replace(/(\d{4})(?=\d)/g, '$1 ');
}

export function formatarValidade(texto: string): string {
  const digitos = somenteDigitos(texto).slice(0, 4);
  return digitos.length > 2
    ? `${digitos.slice(0, 2)}/${digitos.slice(2)}`
    : digitos;
}

export function formatarCpf(texto: string): string {
  const d = somenteDigitos(texto).slice(0, 11);
  return d
    .replace(/(\d{3})(\d)/, '$1.$2')
    .replace(/(\d{3})(\d)/, '$1.$2')
    .replace(/(\d{3})(\d{1,2})$/, '$1-$2');
}

function luhnValido(numero: string): boolean {
  let soma = 0;
  let dobrar = false;
  for (let i = numero.length - 1; i >= 0; i -= 1) {
    let digito = Number(numero[i]);
    if (dobrar) {
      digito *= 2;
      if (digito > 9) digito -= 9;
    }
    soma += digito;
    dobrar = !dobrar;
  }
  return numero.length >= 13 && soma % 10 === 0;
}

export function validarCartao(dados: DadosCartao): string | null {
  const numero = somenteDigitos(dados.numero);
  if (!luhnValido(numero)) return 'Confira o número do cartão.';
  const [mesTexto, anoTexto] = dados.validade.split('/');
  const mes = Number(mesTexto);
  const ano = 2000 + Number(anoTexto);
  if (!mes || mes < 1 || mes > 12 || !anoTexto || anoTexto.length !== 2) {
    return 'Confira a validade do cartão (MM/AA).';
  }
  const agora = new Date();
  if (
    ano < agora.getFullYear() ||
    (ano === agora.getFullYear() && mes < agora.getMonth() + 1)
  ) {
    return 'Este cartão está vencido.';
  }
  if (!/^\d{3,4}$/.test(somenteDigitos(dados.cvv))) {
    return 'Confira o código de segurança (CVV).';
  }
  if (dados.titular.trim().length < 3) {
    return 'Informe o nome impresso no cartão.';
  }
  if (somenteDigitos(dados.cpf).length !== 11) {
    return 'Informe o CPF do titular do cartão.';
  }
  return null;
}

async function lerJson(resposta: Response): Promise<Record<string, unknown>> {
  try {
    const dados: unknown = await resposta.json();
    return dados && typeof dados === 'object'
      ? (dados as Record<string, unknown>)
      : {};
  } catch {
    return {};
  }
}

function mensagemProvedor(dados: Record<string, unknown>): string {
  const causas = dados.cause;
  if (Array.isArray(causas) && causas.length > 0) {
    const primeira = causas[0] as Record<string, unknown>;
    const texto = primeira?.description ?? primeira?.code;
    if (typeof texto === 'string' && texto.trim()) return texto.trim();
  }
  for (const chave of ['message', 'error', 'detail']) {
    const valor = dados[chave];
    if (typeof valor === 'string' && valor.trim()) return valor.trim();
  }
  return 'Confira os dados do cartão e tente de novo.';
}

export async function tokenizarCartaoMercadoPago(
  publicKey: string,
  dados: DadosCartao,
): Promise<CartaoTokenizado> {
  const numero = somenteDigitos(dados.numero);
  const [mesTexto, anoTexto] = dados.validade.split('/');
  const chave = encodeURIComponent(publicKey);

  // Bandeira/emissor pelo BIN (6 primeiros digitos), como o
  // CardForm web faz ao digitar.
  let paymentMethodId = '';
  let issuerId = '';
  try {
    const busca = await fetch(
      `https://api.mercadopago.com/v1/payment_methods/search?public_key=${chave}&bin=${numero.slice(0, 6)}`,
      { headers: { Accept: 'application/json' } },
    );
    const corpo = await lerJson(busca);
    const resultados = Array.isArray(corpo.results)
      ? (corpo.results as Record<string, unknown>[])
      : [];
    const metodo =
      resultados.find((item) => item.payment_type_id === 'credit_card') ??
      resultados[0];
    if (metodo) {
      paymentMethodId = String(metodo.id ?? '');
      const emissor = metodo.issuer as Record<string, unknown> | undefined;
      issuerId = emissor?.id != null ? String(emissor.id) : '';
    }
  } catch {
    // Sem bandeira o token ainda nasce; o servidor consulta o
    // token para a mascara e o provedor recusa honesto se faltar.
  }

  let resposta: Response;
  try {
    resposta = await fetch(
      `https://api.mercadopago.com/v1/card_tokens?public_key=${chave}`,
      {
        method: 'POST',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          card_number: numero,
          expiration_month: Number(mesTexto),
          expiration_year: 2000 + Number(anoTexto),
          security_code: somenteDigitos(dados.cvv),
          cardholder: {
            name: dados.titular.trim().toUpperCase(),
            identification: {
              type: 'CPF',
              number: somenteDigitos(dados.cpf),
            },
          },
        }),
      },
    );
  } catch {
    throw new Error(
      'Sem conexão com o provedor de pagamento. Confira a internet e tente de novo.',
    );
  }
  const corpo = await lerJson(resposta);
  const token = typeof corpo.id === 'string' ? corpo.id : '';
  if (!resposta.ok || !token) {
    throw new Error(mensagemProvedor(corpo));
  }
  return {
    card_token_id: token,
    payment_method_id: paymentMethodId,
    issuer_id: issuerId,
    cartao_final: String(corpo.last_four_digits ?? numero.slice(-4)),
  };
}
