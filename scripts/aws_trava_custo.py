"""Trava de custo da conta AWS do Routify: apaga tudo que cobra antes de o crédito ou os 6 meses acabarem.

O mesmo arquivo é a função Lambda (`handler`, uma vez por dia) e o instalador dela.

    python3 aws_trava_custo.py            # no CloudShell, como dono da conta: instala e mostra a decisão de hoje
    python3 aws_trava_custo.py --teste    # em qualquer máquina: confere a regra, sem AWS

No plano Free a própria AWS fecha a conta no fim e não cobra. A trava existe para o caso de a conta ter virado
paga (entrar numa Organization, por exemplo, converte sozinho) e para o desligamento não depender disso.
Desligar = encerrar a EC2 (o disco vai junto), o que é definitivo: o código está no GitHub e os dados no Supabase.
"""
import datetime as dt
import io
import json
import sys
import time
import zipfile

REGIAO = "us-east-1"
NOME = "routify-trava-custo"
# A conta gasta ~US$ 0,65/dia e o saldo da AWS pode atrasar um dia: 3 dólares dão folga de ~4 dias.
MARGEM_USD = 3.0
# Conta criada em 2026-09-23; os 6 meses acabam em 2027-03-23.
LIMITE = dt.date(2027, 3, 21)


def motivo_para_desligar(plano: dict, hoje: dt.date) -> str | None:
    """None = segue no ar. `plano` é a resposta de freetier:GetAccountPlanState ({} se a consulta falhou)."""
    if hoje >= LIMITE:
        return f"fim dos 6 meses (limite {LIMITE})"
    saldo = (plano.get("accountPlanRemainingCredits") or {}).get("amount")
    if saldo is not None and saldo < MARGEM_USD:
        return f"crédito no fim (US$ {saldo:.2f})"
    if saldo is None and plano.get("accountPlanType") == "PAID":
        return "conta no plano pago e sem saldo de crédito"
    return None


def desligar(ec2, plano: dict) -> dict:
    """Idempotente: rodar de novo no dia seguinte termina o que tiver faltado."""
    vivas = [{"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped"]}]
    ids = [i["InstanceId"] for r in ec2.describe_instances(Filters=vivas)["Reservations"] for i in r["Instances"]]
    if ids:
        ec2.terminate_instances(InstanceIds=ids)
        ec2.get_waiter("instance_terminated").wait(InstanceIds=ids)
    ips = []
    # No plano Free o IP não cobra, e soltá-lo com o DNS ainda apontando para ele deixaria outra pessoa
    # responder por api-routify. Fora do Free, IP parado cobra: solta.
    if plano.get("accountPlanType") != "FREE":
        for e in ec2.describe_addresses()["Addresses"]:
            ec2.release_address(AllocationId=e["AllocationId"])
            ips.append(e["AllocationId"])
    return {"instancias": ids, "ips": ips}


def handler(evento, _contexto=None):
    import boto3

    plano, erro = {}, None
    try:
        plano = boto3.client("freetier", region_name=REGIAO).get_account_plan_state()
    except Exception as e:  # sem o saldo, a data ainda decide
        erro = e
    motivo = motivo_para_desligar(plano, dt.datetime.now(dt.timezone.utc).date())
    saida = {
        "plano": plano.get("accountPlanType"),
        "saldo": plano.get("accountPlanRemainingCredits"),
        "expira": str(plano.get("accountPlanExpirationDate")),
        "erro": str(erro) if erro else None,
        "desligar": motivo,
    }
    if motivo and not (evento or {}).get("simular"):
        saida["desligado"] = desligar(boto3.client("ec2", region_name=REGIAO), plano)
    print(json.dumps(saida, ensure_ascii=False))
    if erro and not motivo and not (evento or {}).get("simular"):
        raise erro  # aparece como falha da Lambda, que tenta de novo
    return saida


def instalar() -> None:
    import boto3

    conta = boto3.client("sts").get_caller_identity()["Account"]
    iam = boto3.client("iam")
    lamb = boto3.client("lambda", region_name=REGIAO)
    agenda = boto3.client("scheduler", region_name=REGIAO)
    funcao = f"arn:aws:lambda:{REGIAO}:{conta}:function:{NOME}"
    papel = f"arn:aws:iam::{conta}:role/{NOME}"

    confianca = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Action": "sts:AssumeRole",
        "Principal": {"Service": ["lambda.amazonaws.com", "scheduler.amazonaws.com"]}}]}
    politica = {"Version": "2012-10-17", "Statement": [
        {"Sid": "Ler", "Effect": "Allow", "Resource": "*",
         "Action": ["freetier:GetAccountPlanState", "ec2:DescribeInstances", "ec2:DescribeAddresses"]},
        {"Sid": "Desligar", "Effect": "Allow", "Action": ["ec2:TerminateInstances", "ec2:ReleaseAddress"],
         "Resource": [f"arn:aws:ec2:{REGIAO}:{conta}:instance/*", f"arn:aws:ec2:{REGIAO}:{conta}:elastic-ip/*"]},
        {"Sid": "Agenda", "Effect": "Allow", "Action": "lambda:InvokeFunction", "Resource": funcao},
        {"Sid": "Log", "Effect": "Allow", "Resource": f"arn:aws:logs:{REGIAO}:{conta}:*",
         "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]}]}
    try:
        iam.create_role(RoleName=NOME, AssumeRolePolicyDocument=json.dumps(confianca))
        novo = True
    except iam.exceptions.EntityAlreadyExistsException:
        novo = False
    iam.put_role_policy(RoleName=NOME, PolicyName=NOME, PolicyDocument=json.dumps(politica))
    if novo:
        time.sleep(15)  # IAM é eventualmente consistente

    pacote = io.BytesIO()
    with zipfile.ZipFile(pacote, "w") as z:
        with open(__file__, encoding="utf-8") as f:
            z.writestr("aws_trava_custo.py", f.read())
    try:
        lamb.create_function(FunctionName=NOME, Runtime="python3.13", Role=papel, Timeout=600,
                             Handler="aws_trava_custo.handler", Code={"ZipFile": pacote.getvalue()})
    except lamb.exceptions.ResourceConflictException:
        lamb.update_function_code(FunctionName=NOME, ZipFile=pacote.getvalue())
    lamb.get_waiter("function_active_v2").wait(FunctionName=NOME)
    lamb.get_waiter("function_updated_v2").wait(FunctionName=NOME)

    r = lamb.invoke(FunctionName=NOME, Payload=json.dumps({"simular": True}))
    saida = json.loads(r["Payload"].read())
    print("Simulação (nada foi desligado):")
    print(json.dumps(saida, ensure_ascii=False, indent=2))
    if r.get("FunctionError") or saida.get("erro"):
        sys.exit("A Lambda não conseguiu ler o plano. Agenda NÃO criada.")
    if saida["desligar"]:
        sys.exit("Pela regra, desligaria já na primeira execução. Agenda NÃO criada.")

    try:
        agenda.create_schedule(Name=NOME, ScheduleExpression="rate(1 day)", FlexibleTimeWindow={"Mode": "OFF"},
                               Target={"Arn": funcao, "RoleArn": papel})
    except agenda.exceptions.ConflictException:
        pass  # já existia
    print(f"Agenda {agenda.get_schedule(Name=NOME)['State']}: confere todo dia, desliga com saldo < US$ {MARGEM_USD:.0f} "
          f"ou em {LIMITE}.")


def teste() -> None:
    hoje = dt.date(2026, 12, 13)

    def plano(tipo, saldo=None):
        p = {"accountPlanType": tipo}
        return p if saldo is None else {**p, "accountPlanRemainingCredits": {"amount": saldo, "unit": "USD"}}

    assert motivo_para_desligar(plano("FREE", 45.0), hoje) is None
    assert motivo_para_desligar(plano("PAID", 45.0), hoje) is None
    assert motivo_para_desligar(plano("FREE", 2.99), hoje)
    assert motivo_para_desligar(plano("PAID", 0.0), hoje)
    assert motivo_para_desligar(plano("PAID"), hoje)
    assert motivo_para_desligar({}, hoje) is None  # consulta falhou: não apaga por engano
    assert motivo_para_desligar({}, LIMITE)
    assert motivo_para_desligar(plano("FREE", 45.0), LIMITE)

    class Ec2:
        def __init__(self, ids):
            self.ids, self.feito = ids, []

        def describe_instances(self, Filters):
            return {"Reservations": [{"Instances": [{"InstanceId": i}]} for i in self.ids]}

        def terminate_instances(self, InstanceIds):
            self.feito.append(("encerrar", InstanceIds))

        def get_waiter(self, _nome):
            return self

        def wait(self, InstanceIds):
            self.feito.append(("esperar", InstanceIds))

        def describe_addresses(self):
            return {"Addresses": [{"AllocationId": "eip-1"}]}

        def release_address(self, AllocationId):
            self.feito.append(("soltar", AllocationId))

    pago, livre, vazio = Ec2(["i-1", "i-2"]), Ec2(["i-1"]), Ec2([])
    desligar(pago, plano("PAID"))
    desligar(livre, plano("FREE", 1.0))
    desligar(vazio, plano("FREE", 1.0))
    assert pago.feito == [("encerrar", ["i-1", "i-2"]), ("esperar", ["i-1", "i-2"]), ("soltar", "eip-1")]
    assert livre.feito == [("encerrar", ["i-1"]), ("esperar", ["i-1"])]
    assert vazio.feito == []
    print("ok")


if __name__ == "__main__":
    teste() if "--teste" in sys.argv else instalar()
