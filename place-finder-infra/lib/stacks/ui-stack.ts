import * as cdk from "aws-cdk-lib/core";
import { Construct } from "constructs";
import * as iam from "aws-cdk-lib/aws-iam";
import * as apprunner from "aws-cdk-lib/aws-apprunner";
import { BaseStackProps } from "../types";

export interface UiStackProps extends BaseStackProps {
  /** Full ECR image URI for the UI container */
  uiImageUri: string;
  /** UI ECR repository ARN (from EcrStack) — for IAM pull permissions */
  uiEcrRepoArn: string;
  /** Agent Runtime ARN (from AgentStack) — passed to the UI as env var */
  agentRuntimeArn: string;
}

/**
 * UI infrastructure stack.
 *
 * Provisions:
 *  - AWS App Runner service running the Chainlit UI container
 *  - IAM access role for ECR image pull
 *  - IAM instance role for AgentCore Runtime invocation
 */
export class UiStack extends cdk.Stack {
  /** The public App Runner service URL */
  readonly serviceUrl: string;

  constructor(scope: Construct, id: string, props: UiStackProps) {
    super(scope, id, props);

    const region = cdk.Stack.of(this).region;
    const accountId = cdk.Stack.of(this).account;

    // =========================================================================
    // IAM — Access role (App Runner pulls from ECR)
    // =========================================================================

    const accessRole = new iam.Role(this, "AppRunnerAccessRole", {
      roleName: `${props.appName}-ui-apprunner-access`,
      assumedBy: new iam.ServicePrincipal("build.apprunner.amazonaws.com"),
    });

    accessRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "ECRPullImage",
        effect: iam.Effect.ALLOW,
        actions: [
          "ecr:BatchGetImage",
          "ecr:GetDownloadUrlForLayer",
          "ecr:BatchCheckLayerAvailability",
          "ecr:DescribeImages",
        ],
        resources: [props.uiEcrRepoArn],
      }),
    );

    accessRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "ECRAuth",
        effect: iam.Effect.ALLOW,
        actions: ["ecr:GetAuthorizationToken"],
        resources: ["*"],
      }),
    );

    // =========================================================================
    // IAM — Instance role (running container calls AgentCore)
    // =========================================================================

    const instanceRole = new iam.Role(this, "AppRunnerInstanceRole", {
      roleName: `${props.appName}-ui-apprunner-instance`,
      assumedBy: new iam.ServicePrincipal("tasks.apprunner.amazonaws.com"),
    });

    instanceRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "AgentCoreInvoke",
        effect: iam.Effect.ALLOW,
        actions: ["bedrock-agentcore:InvokeAgentRuntime"],
        resources: [
          `arn:aws:bedrock-agentcore:${region}:${accountId}:runtime/*`,
        ],
      }),
    );

    // =========================================================================
    // App Runner Service
    // =========================================================================

    const service = new apprunner.CfnService(this, "UiService", {
      serviceName: `${props.appName}-ui`,
      sourceConfiguration: {
        authenticationConfiguration: {
          accessRoleArn: accessRole.roleArn,
        },
        autoDeploymentsEnabled: true,
        imageRepository: {
          imageIdentifier: props.uiImageUri,
          imageRepositoryType: "ECR",
          imageConfiguration: {
            port: "8000",
            runtimeEnvironmentVariables: [
              { name: "AGENT_CONNECTION_MODE", value: "aws" },
              { name: "AGENT_RUNTIME_ARN", value: props.agentRuntimeArn },
              { name: "AWS_REGION", value: region },
            ],
          },
        },
      },
      instanceConfiguration: {
        cpu: "1024",
        memory: "2048",
        instanceRoleArn: instanceRole.roleArn,
      },
      healthCheckConfiguration: {
        protocol: "TCP",
        interval: 10,
        timeout: 5,
        healthyThreshold: 1,
        unhealthyThreshold: 5,
      },
    });

    this.serviceUrl = service.attrServiceUrl;

    // =========================================================================
    // Stack Outputs
    // =========================================================================

    new cdk.CfnOutput(this, "UiServiceUrl", {
      value: `https://${service.attrServiceUrl}`,
      description: "Chainlit UI public URL (App Runner)",
      exportName: `${props.appName}-UiServiceUrl`,
    });

    new cdk.CfnOutput(this, "UiServiceArn", {
      value: service.attrServiceArn,
      description: "App Runner Service ARN",
      exportName: `${props.appName}-UiServiceArn`,
    });
  }
}
