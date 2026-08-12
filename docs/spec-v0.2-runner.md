# RegLane Runner Specification v0.2

## 1. Purpose

RegLane Runner v0.2 defines a local, configuration-driven command executor for a lane that has
already been selected.

The intended pipeline is:

    declared change set
        -> reglane select
        -> selected lane
        -> reglane run
        -> trusted, explicit check plan
        -> sequential check execution
        -> structured result

The Runner exists to turn a selected lane into a small, auditable set of checks. It does not
classify changed files, infer a lane, replace CI policy, or make an untrusted repository safe to
execute.

The v0.2 Runner scope is limited to:

- loading and strictly validating a separate Runner configuration;
- turning one explicit lane into an ordered, finite check plan;
- preflighting, starting, observing, timing out, and reporting local child processes;
- bounded handling of child standard output and standard error;
- deterministic structured result assembly and canonical JSON rendering;
- a local CLI command named reglane run;
- unit, contract, integration, security, and cross-platform tests for this behavior.

The normative words MUST, MUST NOT, REQUIRED, SHALL, SHALL NOT, SHOULD, SHOULD NOT, and MAY in
this document are to be interpreted as requirements for a conforming v0.2 implementation.

This document specifies behavior. It does not implement a Runner.

---

## 2. Relationship to v0.1

docs/spec-v0.1.md remains the frozen normative specification for the v0.1 selection engine. This
document does not amend, reinterpret, or supersede any v0.1 rule.

The separation is strict:

- reglane select consumes selection configuration and produces a lane.
- reglane run consumes an explicit lane and Runner configuration and produces a run result.
- reglane run MUST NOT collect changed files, invoke Git to select a lane, load reglane.yml, or
  change selection semantics.
- reglane select MUST NOT load reglane-run.yml, produce a command plan, or execute a check.
- A caller that needs both operations MUST invoke them as separate, reviewable steps.

The fixed lane names remain:

- noop
- docs
- syntax
- focused
- full

Runner v0.2 uses these names only as stable inputs to an explicit mapping. It does not compare
their ranks, infer inheritance, or add a new lane. The lane rank and all selection behavior remain
owned by v0.1.

A v0.1 user who never creates Runner configuration MUST continue to use:

    reglane select

without any behavior, output, schema, package requirement, or JSON selection v1 change. Existing
selection configuration remains reglane.yml version 1. Existing selection JSON remains
schema_version "1" with kind "selection" or kind "validation".

The new Runner JSON is a distinct contract identified by kind "run". Its schema_version "1" is a
version number for the Runner JSON family, not a change to selection JSON v1.

---

## 3. Architecture Review and Final Decisions

### 3.1 Configuration boundary

Option A: extend reglane.yml with executable checks.

- Benefit: one file and one loader.
- Cost: it conflates path-matching data with command execution authority, requires changing the
  frozen v0.1 schema, and makes a PR-controlled selection file a command-control surface.
- Decision: rejected.

Option B: use a separate reglane-run.yml.

- Benefit: execution authority is visible as a separate artifact, has an independent strict
  schema, and can be sourced from a different trusted checkout than the selected workspace.
- Cost: a repository has two configuration files when it uses both products.
- Decision: accepted.

Option C: keep Runner configuration only inside installed package code.

- Benefit: a small trusted surface in CI.
- Cost: it removes repository-owned check definitions and makes local adoption and review
  needlessly inflexible.
- Decision: rejected for v0.2. A trusted Runner configuration file is the explicit policy surface.

Final decision: Runner configuration is a distinct file named reglane-run.yml by default. Its
schema is independent from reglane.yml version 1. A Runner implementation MUST reject Runner
fields in reglane.yml through the existing v0.1 validation rules and MUST reject selection fields
in reglane-run.yml through the Runner validation rules.

### 3.2 Trusted configuration source

Option A: execute the Runner configuration in the PR head checkout.

- Benefit: the PR can add a check and see it immediately.
- Cost: a malicious PR can replace argv values and cause a trusted workflow to run arbitrary
  commands.
- Decision: rejected for CI.

Option B: read configuration from a moving branch name such as main.

- Benefit: simple workflow syntax.
- Cost: a branch name can move between selection and execution, so it is not a reproducible or
  auditable policy source.
- Decision: rejected for CI.

Option C: materialize configuration from the exact protected base commit of the event and pass
that file explicitly to a trusted Runner binary.

- Benefit: the policy is tied to one immutable commit object, while the check working tree may
  remain the PR head checkout.
- Cost: the CI workflow needs a second, trusted checkout or an equivalent protected
  materialization step.
- Decision: accepted.

Final decision: local use may load an operator-chosen file. A conforming CI integration MUST use
an explicit --config file materialized from the exact base commit for that event, not a path in
the PR workspace and not a moving branch ref. The Runner binary used in that integration MUST
also come from a trusted release or that exact trusted base checkout.

### 3.3 Command model

Option A: shell command strings.

- Benefit: familiar syntax for short command chains.
- Cost: interpolation, quoting, shell-specific behavior, metacharacter injection, and different
  Windows and POSIX semantics.
- Decision: rejected.

Option B: an argv list executed with shell=False.

- Benefit: executable and arguments stay distinct; no shell parser receives configuration values;
  the model is portable through Python subprocess APIs.
- Cost: command chains must be represented as separate checks rather than shell syntax.
- Decision: accepted.

Final decision: every check uses a non-empty argv list. The Runner MUST use shell=False and MUST
NOT split, join, interpolate, expand, or otherwise parse argv strings as shell language.

### 3.4 Lane mapping

Option A: higher lanes implicitly inherit lower-lane checks.

- Benefit: shorter configuration.
- Cost: a reviewer cannot tell the exact command plan for one lane from that lane's mapping, and a
  lower-lane edit can silently change a higher lane.
- Decision: rejected.

Option B: every lane lists its check IDs explicitly and in order.

- Benefit: the whole plan is visible at one location and its order is reviewable.
- Cost: repeated check IDs across lanes are intentional duplication.
- Decision: accepted.

Final decision: every lane has an explicit ordered list. No lane inherits another lane. The same
check may appear in more than one lane but may not appear twice in the same lane.

### 3.5 Environment and executable policy

Option A: inherit the complete parent environment and let configuration add environment values.

- Benefit: compatibility with ad hoc local commands.
- Cost: secrets, tokens, host-specific behavior, and PATH manipulation reach untrusted child
  code.
- Decision: rejected.

Option B: construct a small fixed environment, isolate home and temporary directories, and reject
environment settings in configuration.

- Benefit: a smaller secret and reproducibility surface without inventing a secrets manager.
- Cost: checks that depend on ambient user configuration must be redesigned.
- Decision: accepted.

Final decision: child environments are constructed, not copied wholesale. Configuration cannot
set or inherit arbitrary variables. PATH is the one ordinary parent value needed for executable
lookup, and it is validated as a trusted toolchain path before any check starts.

### 3.6 Failure progression

Option A: fail fast on the first failed check.

- Benefit: lower cost after a clear early failure.
- Cost: CI users lose independent diagnostics from later checks.
- Decision: rejected as the fixed v0.2 policy.

Option B: execute every preflight-valid check sequentially and aggregate failures.

- Benefit: better CI diagnosis while preserving a bounded, predictable maximum cost through
  per-check timeouts.
- Cost: later checks run after an earlier check has failed.
- Decision: accepted.

Final decision: all checks are required and the Runner executes all preflight-valid checks in
declared order. There is no continue-on-failure setting because continuation is the fixed v0.2
behavior. A failure that leaves a process unreaped or the Runner internally unsafe stops further
execution.

### 3.7 Child output

Option A: stream child output directly to the Runner's stdout.

- Benefit: familiar live logs.
- Cost: it corrupts machine-readable JSON, permits unbounded output, and can expose secrets.
- Decision: rejected.

Option B: retain and serialize raw child output in Runner JSON.

- Benefit: self-contained diagnostics.
- Cost: no generic redactor can reliably identify every secret; JSON artifacts and CI summaries
  would become an output-exfiltration channel.
- Decision: rejected for v0.2.

Option C: drain both streams with a fixed per-stream cap, report only bounded metadata, and never
write child bytes through Runner output channels.

- Benefit: JSON remains clean and memory is bounded.
- Cost: detailed command diagnostics require an intentionally designed future facility.
- Decision: accepted.

Final decision: v0.2 reports output metadata only. It does not serialize, decode, or print raw
child stdout or stderr.

---

## 4. Threat Model

### 4.1 Assets to protect

The relevant assets are:

- CI secrets, deployment credentials, write-capable tokens, and ambient cloud credentials;
- the trusted Runner binary and its check configuration;
- the integrity of the selected workspace and its repository boundary;
- the machine-readable result channel;
- host resources such as memory, CPU time, process slots, and temporary storage;
- reproducibility of the planned command sequence.

### 4.2 Adversaries and failures

The Runner design assumes any of the following may be untrusted or malformed:

- a pull request head checkout and any source, test, or script in it;
- a Runner configuration file from that checkout;
- a PR-modified workflow definition when the event model permits it;
- check arguments when configuration provenance is not trusted;
- a repository path, cwd symlink, or executable symlink that attempts to escape the repository;
- PATH entries or executables replaced by an untrusted setup step;
- child output designed to flood pipes or include invalid byte sequences;
- a child process that hangs, forks descendants, or attempts to detach;
- a concurrently changing working tree.

### 4.3 Security boundary

RegLane Runner is a command executor. An argv model prevents the Runner from interpreting a
shell string; it does not make a malicious command configuration safe. A trusted configuration
can intentionally run a hostile executable, and a check can intentionally execute hostile
repository code. The security boundary is therefore the provenance of the Runner binary,
configuration, workflow, toolchain PATH, and child environment.

The Runner is not a sandbox, container runtime, permission system, secret manager, malware
scanner, network firewall, or process-tree supervisor. It MUST NOT claim any of those properties.

Trusting a check authorizes more than the direct argv[0] process. It also authorizes the behavior
that executable obtains from the PR workspace, including imported modules, test files, build hooks,
plugins, tool configuration, scripts, and descendants. A trusted configuration is therefore a
capability grant to the complete transitive behavior of each check, not an allowlist of every
process that may appear below it. The Runner cannot make a check that executes PR-controlled code
behave as a data-only check.

### 4.4 Required operational assumptions

For a security-sensitive invocation:

- the Runner process starts before any untrusted check code;
- the trusted workflow or controller, Runner installation, execution configuration, PATH
  toolchain, and invocation arguments cannot be replaced by the PR head;
- no secrets or write-capable credentials are available to the child environment;
- the trusted configuration names checks appropriate for the trust level of the workspace;
- no concurrent adversary can replace filesystem objects between validation and process creation.

The cwd and executable checks in this specification reduce common escape paths. They cannot close
all time-of-check to time-of-use races on a general-purpose filesystem. A workflow requiring a
stronger boundary MUST use an external sandbox; that is outside v0.2.

---

## 5. Configuration Model

### 5.1 File identity and resolution

The default Runner configuration filename is:

    reglane-run.yml

It is independent from reglane.yml. The default is resolved relative to the repository root
selected by --repo.

For reglane run:

- --repo names an existing directory and defaults to the current directory.
- The resolved repository root is the canonical directory obtained by resolving --repo once.
- Git discovery is not required for Runner operation.
- A relative --config value is a repository-relative POSIX path resolved from that canonical root.
- A relative --config value MUST reject an empty value, NUL byte, absolute path, drive-qualified
  path, UNC path, or any dot-dot segment.
- After filesystem-link resolution, a relative --config value MUST remain equal to or contained
  by the canonical repository root. An external trusted configuration must use an absolute
  --config value instead.
- An absolute --config value is allowed only so a CI integration can point at a separately
  materialized trusted configuration file.
- The selected configuration file MUST be an existing regular file and MUST NOT itself be a
  symlink.
- A configuration file larger than 1 MiB is invalid.
- The Runner MUST open and read the selected configuration exactly once before any check process
  starts, validate the bytes from that same open file, and retain only the resulting immutable
  in-memory model. It MUST NOT reopen or reload the configuration after untrusted code executes.
- Configuration paths and resolved locations MUST NOT appear in text or JSON product output.

An absolute --config path is a source selector, not proof that the file is trusted. Section 6
defines how CI establishes that trust.

### 5.2 Configuration schema

The Runner schema begins at version 1. This version is unrelated to reglane.yml version 1 and
does not alter it.

The top-level YAML value MUST be a mapping with exactly these keys:

- version: required integer 1;
- checks: required, non-empty mapping of check IDs to check mappings;
- lanes: required mapping with exactly the five fixed lane keys.

A conforming loader MUST use a safe YAML parser that detects duplicate mapping keys. It MUST accept
only ordinary mappings, lists, strings, and integers that satisfy this schema. Nonstandard tags,
aliases, duplicate keys, unknown keys, unsupported scalar types, and malformed YAML are invalid.

An illustrative configuration is:

    version: 1
    checks:
      config:
        argv:
          - python
          - -m
          - reglane
          - validate-config
          - --config
          - reglane.yml
          - --json
        timeout_seconds: 120
      unit:
        argv:
          - python
          - -m
          - pytest
          - tests/unit
        cwd: .
        timeout_seconds: 300
    lanes:
      noop: []
      docs:
        - config
      syntax:
        - config
      focused:
        - config
        - unit
      full:
        - config
        - unit

The example is illustrative only. It neither defines a universal check set nor changes the
repository's current CI workflow.

### 5.3 Check mapping schema

Each checks key is a command ID. It MUST:

- be unique;
- match the ASCII identifier expression ^[a-z][a-z0-9_]{0,63}$;
- be referenced by at least one non-noop lane;
- not use a reserved future feature name as an alternative configuration key.

Each check value MUST be a mapping with exactly these allowed keys:

- argv: required;
- cwd: optional;
- timeout_seconds: optional.

The following are intentionally unsupported and MUST be rejected as unknown keys:

- command;
- shell;
- script;
- executable;
- env;
- inherit_env;
- required;
- optional;
- continue_on_failure;
- depends_on;
- platform;
- output;
- stdin.

The argv value MUST be a non-empty list of 1 through 128 non-empty strings. Each string MUST
contain no NUL byte and MUST encode to no more than 4,096 UTF-8 bytes. The total UTF-8 byte length
of the list, including one separator byte per adjacent element, MUST be no more than 32 KiB.

argv[0] is the executable token. It MUST be a bare executable name: it MUST NOT contain slash,
backslash, a drive prefix, a UNC prefix, a NUL byte, or the values dot or dot-dot. It is resolved
from the validated child PATH as described in section 7. Arguments after argv[0] are opaque,
literal strings to the Runner. They may contain Unicode, spaces, path separators, or shell
metacharacters.

The cwd value defaults to ".". When present, it MUST be a repository-relative POSIX directory
path. It is normalized by converting backslashes to slashes and removing redundant dot segments.
It MUST reject an empty result, NUL byte, absolute path, drive-qualified path, UNC path, or any
dot-dot segment. Section 9 defines the filesystem boundary check that happens before execution.

timeout_seconds defaults to 900. When present, it MUST be an integer from 1 through 3,600,
inclusive. Boolean values are not integers for this schema.

Every check is required in v0.2. The configuration has no optional or advisory check mechanism.

### 5.4 Lane mapping schema

lanes MUST be a mapping with exactly these keys:

- noop;
- docs;
- syntax;
- focused;
- full.

Each value MUST be a list of check IDs. The noop list MUST be exactly empty. Each non-noop list
MUST be non-empty.

Each listed ID MUST exist in checks. An ID MUST NOT appear more than once in the same lane list.
An ID MAY appear in multiple different lane lists. Every check ID in checks MUST appear in at least
one lane list, so hidden unused commands cannot exist in a valid configuration.

The list order is the complete execution order for that lane. Mapping key order in YAML has no
effect. There is no implicit inheritance, escalation, de-duplication across positions, dynamic
path matching, or fallback command.

### 5.5 Configuration validation behavior

Configuration is validated completely before any child process is started. An invalid or
unreadable Runner configuration is an expected operational failure and MUST result in a fail-closed
RunResult with no process execution.

Stable Runner configuration error codes include:

- runner_config_unreadable;
- runner_config_path_invalid;
- runner_config_too_large;
- runner_config_invalid_yaml;
- runner_config_invalid_schema.

Raw YAML exceptions, configuration bytes, filenames, absolute locations, and environment values
MUST NOT be emitted in product output.

---

## 6. Trust Boundary

### 6.1 Local development

For a local invocation, the person launching reglane run is the trust decision maker. The default
reglane-run.yml or an explicitly supplied --config file is treated as operator-chosen command
policy. Local users SHOULD inspect that file and use --dry-run before executing a configuration
obtained from another person or repository.

The Runner's restrictive child environment still applies locally. It is a safety baseline, not a
claim that local execution of an unreviewed configuration is safe.

### 6.2 CI pull request policy

In CI, a pull request head is untrusted. A conforming CI integration MUST use all of the following
rules:

1. The workflow or controller that selects the Runner binary, --config, --repo, --lane, and PATH
   MUST itself come from the exact base commit or an immutable, provider-enforced trusted source.
   A workflow definition, wrapper, composite action, or invocation argument from the PR head MUST
   NOT control or replace those values. A provider mode that executes a PR-modified workflow does
   not by itself satisfy this trusted-policy boundary.
2. The trusted Runner binary MUST be installed from an immutable trusted release or from a checkout
   of the exact base commit. It MUST NOT be imported or installed from the PR head checkout.
3. The trusted Runner configuration MUST be the reglane-run.yml blob from the exact base commit of
   the pull request event. The base SHA is the event's immutable base commit SHA, not a branch name
   such as main and not a later merge commit. Trusted policy MUST also verify that the event targets
   an allowed protected base ref; an event-supplied SHA from an attacker-controlled base branch is
   not a trusted base commit.
4. The base configuration MUST be materialized outside the PR workspace, for example in a separate
   protected base checkout or an event-owned temporary directory. The job MUST pass that exact file
   through --config.
5. The PR head checkout MAY be used only as --repo, the workspace in which trusted checks inspect
   and execute the proposed code.
6. The workflow MUST NOT substitute the PR copy of reglane-run.yml if base configuration loading,
   validation, or trusted Runner installation fails.
7. The job that executes the PR workspace MUST be unprivileged and ephemeral: no repository
   secrets, deployment credentials, write-capable token, persistent credentials, internal-network
   trust, or shared mutable state may be available through environment values, files, inherited
   handles, caches, services, or runner reuse. GitHub integrations SHOULD use an explicit read-only
   permissions declaration and disabled persisted checkout credentials. A self-hosted runner does
   not satisfy this profile unless equivalent isolation is independently enforced.
8. The trusted Runner installation and PATH toolchain MUST remain outside the PR workspace and
   protected from modification by PR-controlled processes for the entire run. If the child
   security context can rewrite them, the integration does not satisfy the trusted-executable
   boundary.
9. A privileged pull_request_target, workflow_run, scheduled, or manually dispatched job MUST NOT
   execute reglane run against a PR head workspace. It may inspect trusted base content only.
10. The trusted controller MUST treat a missing, malformed, non-canonical, extra-byte-contaminated,
    or exit-code-inconsistent RunResult as CI failure. It MUST require Runner process exit 0,
    exactly one canonical kind "run" JSON object, the requested lane and mode, result PASS for
    execute mode or DRY_RUN for dry-run mode, and an empty errors array before accepting success.

The intended CI topology is:

    trusted base commit checkout
        -> trusted Runner binary
        -> trusted reglane-run.yml passed through --config

    untrusted PR head checkout
        -> --repo target for the check processes

This topology prevents a PR edit to reglane-run.yml from changing that PR's command plan. It does
not make the PR's code safe to execute; the unprivileged environment is still required.

The Runner cannot prove that an arbitrary filesystem path came from a protected base commit. It
MUST NOT represent a pathname as evidence of trust. The CI workflow is responsible for establishing
provenance before invoking the Runner. If it cannot establish the exact base configuration and
trusted Runner binary, it MUST fail the job before invocation rather than fall back to a worktree
configuration. No RunResult is a substitute for this failed CI provenance check.

For an interpreter-based Runner installation, the trusted controller MUST launch the Runner from
outside the PR workspace with import and startup-hook resolution that excludes the PR workspace.
It MUST remove or override parent values such as PYTHONPATH, PYTHONHOME, and user-site settings
before Runner startup. Invoking python -m reglane from the PR workspace is non-conforming unless
the controller independently proves that no PR path can participate in Runner import resolution.

### 6.3 Relationship to selection policy

The Runner does not select a lane. A CI integration normally obtains the lane in a separately
audited selection step and passes it as --lane.

In CI, --lane MUST come from a successfully validated canonical selection result produced by the
trusted v0.1 selector under its own conforming CI policy, or from an equally trusted fixed CI
policy such as always-full validation. The integration MUST validate kind, result, exit_code,
lane, source_mode where applicable, and empty errors before invocation. A missing, malformed,
failed, or untrusted selection result MUST fail the CI policy step; it MUST NOT default to noop or
another lower lane. PR-controlled text MUST NOT be passed directly as --lane.

The selected Runner configuration path is security-sensitive. Any integration that uses
reglane-run.yml MUST ensure its selection policy classifies a change to that file at lane full.
For a v0.1 selection configuration, this SHOULD be an explicit full exact-path rule. A repository
MUST NOT deliberately classify a Runner configuration change to a lower lane merely because the
file contains YAML rather than source code.

v0.1 itself remains unchanged: it does not gain a built-in Runner configuration rule.

### 6.4 Deliberately excluded configuration-reference flag

v0.2 does not add a --config-ref or equivalent Git-reference loader.

Such a feature would make the Runner invoke Git or parse Git internals merely to establish CI
provenance. It would also conflict with the v0.2 --dry-run guarantee that the command starts no
child process. A trusted workflow can materialize the immutable base file before calling the
Runner, which keeps provenance logic explicit and the Runner's execution surface smaller.

---

## 7. Command and Check Model

### 7.1 argv-only invocation

The Runner MUST start a check using an explicit argument vector equivalent to:

    subprocess.Popen(
        argv,
        executable=validated_executable,
        cwd=validated_cwd,
        env=constructed_environment,
        shell=False,
        close_fds=True,
        stdin=DEVNULL,
        stdout=PIPE,
        stderr=PIPE,
        text=False,
    )

The actual implementation MAY use a compatible standard-library API, but it MUST preserve these
semantics:

- shell is false;
- no shell command string exists in the model;
- no configuration string is split on whitespace;
- no configuration string is joined into a command line for shell interpretation;
- no interpolation, glob expansion, command substitution, redirection, pipeline, conditional, or
  variable expansion is performed by RegLane;
- the exact preflight-resolved executable is passed to the native process API without repeating a
  PATH search at process creation;
- all unrelated file descriptors and handles are closed rather than inherited;
- stdin is closed through DEVNULL so checks cannot request interactive input;
- child stdout and stderr are captured as bytes, never inherited directly by the Runner.

For example, the following argv is valid:

    - python
    - -m
    - pytest
    - tests/unit

The following tokens have no special meaning to the Runner when they appear as individual
arguments:

    &&
    ||
    |
    >
    $()
    ;

They are passed literally to the selected executable. Any semantic interpretation performed by
that executable is outside Runner parsing.

Runner v0.2 has no command, script, shell, multiline script, or command-chain field. It also does
not claim that a complete blacklist can determine whether an arbitrary trusted executable will
start a shell. The security control is the trusted-configuration boundary, not an incomplete
interpreter denylist.

### 7.2 Executable resolution and PATH trust

The Runner resolves argv[0] before starting a process by searching the constructed child PATH
entries in their declared order. It MUST NOT invoke a shell or use the check cwd, the repository,
the Windows App Paths registry, file associations, or another implicit search source to resolve an
executable.

The following requirements apply:

- the child PATH is constructed from the one validated PATH value allowed by section 8;
- PATH entries MUST be non-empty absolute directory paths;
- a PATH entry that lexically contains dot or dot-dot segments is invalid;
- every PATH entry is resolved for comparison and MUST remain outside the resolved repository root;
- the selected executable MUST be a regular file accepted by the native process API;
- the selected executable's resolved location MUST remain outside the resolved repository root;
- the exact resolved executable path MUST be revalidated immediately before process creation and
  supplied directly to the native process API; process creation MUST NOT search PATH again;
- on Windows, lookup MUST use only the fixed executable suffixes .COM and .EXE, compared
  case-insensitively; .BAT, .CMD, and every other script or file-association suffix are invalid
  executable results because they may cause command-interpreter or association-based parsing;
- an unresolved, non-regular, inaccessible, or repository-contained executable is a preflight
  failure with a stable executable error code;
- absolute, relative, and repository-local executable paths are not supported in argv[0].

The last rule does not prevent a trusted interpreter from reading a repository-relative script as a
later argument. That behavior is an intentional execution of workspace code and therefore belongs
only in the unprivileged trust profile described in section 6.

Executable lookup is not a security boundary against a compromised host toolchain. CI must supply
a trusted PATH and tool installation before invoking RegLane.

### 7.3 Required checks

Every configured check is required. A lane passes only if every check in that lane exits
successfully. There is no optional status, warning result, continue-on-error switch, retry policy,
or per-check policy override in v0.2.

The fixed execution strategy is sequential continuation:

- all checks are statically preflighted before the first child process starts;
- if preflight succeeds, checks execute in lane-list order;
- a normal non-zero exit or a completed timeout does not prevent later checks from running;
- an unreaped timed-out process, an unsafe internal Runner failure, or an inability to maintain the
  process boundary stops later checks.

---

## 8. Environment Policy

### 8.1 Constructed environment

The child environment MUST NOT be a copy of the parent environment. It is constructed for each
run and then used unchanged for every child process in that run.

The only ordinary parent environment value that MAY be inherited is PATH. On Windows, the minimum
platform bootstrap values SystemRoot and WINDIR MAY also be copied when the native process API
requires them. PATHEXT MUST be set by the Runner to the fixed value .COM;.EXE; it MUST NOT be
inherited. ComSpec MUST NOT be inherited. None of these values are ever reported.

All other parent values MUST be absent, including but not limited to:

- CI and provider-specific variables;
- GitHub, GitLab, Azure, cloud, package-registry, and deployment variables;
- token, key, password, and secret values;
- proxy, credential-helper, and user-agent settings;
- HOME, USERPROFILE, APPDATA, LOCALAPPDATA, and user configuration pointers;
- Python, Node, Ruby, Java, and package-manager injection variables;
- locale values;
- arbitrary environment values passed by a shell wrapper.

The Runner MUST create a private, unpredictable, owner-only temporary directory outside the
repository for the run. It MUST set child home and temporary-directory variables to empty
subdirectories within that private directory:

- on POSIX: HOME and TMPDIR;
- on Windows: HOME, USERPROFILE, APPDATA, LOCALAPPDATA, TEMP, and TMP.

The private directory MUST be removed after the run when possible and MUST NOT be reported.
Cleanup MUST operate only beneath the validated private root and MUST NOT follow a symlink,
junction, mount-point-like reparse point, or other link created by a child. Such entries are
unlinked as entries or cause cleanup to fail closed; their targets are never traversed or removed.
A cleanup failure after all child processes are reaped is a Runner internal failure because it
leaves an unexpected local artifact boundary.

The Runner MUST NOT set configuration-controlled environment variables, expand variable syntax in
argv, read a dotenv file, or support a CLI environment override.

### 8.2 PATH validation

PATH is inherited only after validation:

- it MUST exist and be a string;
- it MUST split into one or more non-empty paths using the host path separator;
- each path MUST be absolute and free of dot and dot-dot segments;
- each path MUST resolve outside the repository root;
- an invalid PATH produces environment_invalid before any child process starts.

The Runner does not serialize PATH, its entries, temporary locations, or any other environment
value. The trusted workflow, not the Runner configuration, owns the installation and integrity of
the allowed executable toolchain.

### 8.3 Secrets

The environment policy is designed to prevent ordinary inherited secrets from reaching check
processes through their child environment or result JSON. It is not same-user process isolation:
where the host permits it, an untrusted check may inspect parent-process state, user-level
credential stores, sockets, files, services, or other resources available to the Runner's OS
identity. A job that exposes secrets or credentials anywhere in that security context is outside
the security profile of this specification.

Configuration authors MUST NOT place secret values in argv. The Runner does not attempt a generic
redaction algorithm and MUST NOT claim that it can detect every secret.

---

## 9. Working Directory and Repository Boundary

The repository root is the canonical resolved directory selected by --repo. A check cwd is
interpreted only relative to that root.

Before static preflight and immediately before each process start, the Runner MUST:

1. validate the cwd string lexically under section 5.3;
2. join it to the canonical repository root without treating it as an absolute replacement;
3. resolve existing filesystem links for the candidate directory;
4. require the resolved candidate to be an existing directory;
5. require the resolved candidate to be equal to or contained by the resolved repository root.

If any step fails, the check has error_code check_cwd_invalid. A cwd that is a symlink to a
directory outside the repository is invalid even when its configured spelling contains no dot-dot
segment.

Containment MUST use native path-component semantics after resolving filesystem links, not a
string-prefix test. On Windows this includes drive and UNC boundaries, case-insensitive component
comparison, and supported junction or reparse-point resolution. An implementation that cannot
resolve the relevant link or reparse-point type MUST fail closed with check_cwd_invalid.

The Runner MUST pass the validated directory to the process API. It MUST NOT pass an unresolved
user spelling, silently fall back to the repository root, or recover from an invalid cwd by
executing elsewhere.

This rule governs the Runner's cwd only. Arguments after argv[0] remain opaque values for the
trusted command, so a command can still open paths according to its own semantics. The Runner does
not provide a filesystem sandbox.

---

## 10. Lane-to-Check Mapping

For a valid configuration, plan construction is exact:

    plan(lane) = lanes[lane]

The caller supplies lane through --lane. The Runner validates that it is one of noop, docs,
syntax, focused, or full, then takes the corresponding explicit list.

The following rules are normative:

- noop always creates an empty plan and starts zero check processes;
- docs, syntax, focused, and full use exactly their own ordered lists;
- higher lanes do not automatically include lower-lane checks;
- a lane list never contains an unknown check ID;
- a repeated ID within one lane is configuration-invalid, not an instruction to rerun a check;
- check mapping order does not influence a plan;
- lane-list order is preserved exactly in CheckResult order;
- no lane can be selected or escalated by the Runner itself;
- a successfully selected full lane remains a valid input and does not imply a Runner failure.

This arrangement makes an audit answerable from configuration alone: for any lane, a reviewer can
read one list and see the complete ordered set of required check IDs.

---

## 11. Runner Algorithm

### 11.1 High-level pseudocode

    function run(args):
        invocation = parse_run_arguments(args)
        # Parser errors exit 2 before a RunResult is required.

        root = resolve_existing_repository_root(invocation.repo)
        if root failed:
            return fail_closed_no_checks(repo_invalid)

        config_path = resolve_runner_config_path(invocation.config, root)
        configuration = load_and_validate_runner_config(config_path)
        if configuration failed:
            return fail_closed_no_checks(configuration_error_codes)

        plan = build_explicit_plan(configuration, invocation.lane)
        # Lane parsing has already guaranteed a fixed lane name.

        if plan is empty:
            if invocation.dry_run:
                return dry_run_result(plan)
            return successful_noop_result()
            # No child environment, PATH, cwd, or executable preflight is needed.

        private_environment = create_private_environment(root)
        if private_environment failed:
            return fail_closed_preflight(plan, environment_invalid)

        prepared = preflight_every_check(plan, root, private_environment)
        if any prepared check failed:
            return finalize_and_cleanup(
                fail_closed_preflight(plan, prepared),
                private_environment
            )
            # No child process has started.

        if invocation.dry_run:
            return finalize_and_cleanup(dry_run_result(plan), private_environment)
            # No child process, Git command, shell, or helper process is started.

        for check in plan in declared order:
            current = revalidate_check_boundary(check, root, private_environment)
            if current failed:
                record_error_for_check_and_continue(current)
                continue

            outcome = execute_one_check(check, current)
            record(outcome)

            if outcome indicates unreaped_timeout_or_unsafe_internal_failure:
                mark_remaining_checks_not_run()
                return finalize_and_cleanup(
                    aggregate_failure(),
                    private_environment
                )

        return finalize_and_cleanup(
            aggregate_all_recorded_checks(),
            private_environment
        )

    function finalize_and_cleanup(result, private_environment):
        if cleanup_private_environment(private_environment) failed:
            # Preserve completed CheckResults, add internal_error, and use FAIL / exit 3.
            return cleanup_internal_failure(result)
        return result

### 11.2 Static preflight

For a non-empty plan, static preflight happens after configuration validation and before a child
process starts. It MUST validate:

- the constructed environment and PATH;
- every planned cwd boundary;
- every planned argv[0] resolution and executable boundary;
- the effective timeout for every check.

If the environment or PATH fails global static preflight, every planned check receives status
ERROR and error_code environment_invalid. Otherwise, if one or more checks fail their per-check
preflight:

- the Runner starts zero children;
- every affected check receives status ERROR and its specific stable error_code;
- every unaffected planned check receives status NOT_RUN with error_code not_run_preflight;
- the RunResult is FAIL with exit code 1;
- errors is the sorted unique set of direct preflight error codes, excluding the derivative
  not_run_preflight marker.

The no-process preflight rule prevents a configuration with one invalid later check from producing
a partial execution of earlier checks. An empty noop plan skips environment, PATH, cwd, and
executable preflight because it can start no child process.

Creating and removing the private environment uses filesystem APIs only. It MUST NOT invoke a
helper process. Therefore dry-run may create and remove this private directory without weakening
its no-child-process guarantee. Private-environment creation failure is environment_invalid.
Cleanup failure is internal_error, preserves already assembled CheckResults, and changes the
RunResult to FAIL with exit code 3.

### 11.3 Dry run

--dry-run performs configuration loading, plan construction, static preflight, cwd resolution, and
executable lookup. It MUST NOT start a child process of any kind. It MUST NOT invoke Git, a shell,
a test, an executable probe, or a helper command.

When static preflight succeeds, --dry-run returns:

- result DRY_RUN;
- exit code 0;
- mode dry_run;
- one PLANNED CheckResult per planned check in stable order;
- no child output metadata beyond zero bytes and false truncation.

When static preflight fails, --dry-run returns the same fail-closed failure form as normal mode and
still starts no child process.

Dry run therefore verifies the trusted static execution plan without claiming that any check has
passed.

### 11.4 Aggregate result

In execute mode:

- PASS means the lane was noop or every planned check has status PASS;
- FAIL means configuration, preflight, process, timeout, output-capture, or required-check failure
  occurred;
- no successful execute-mode run has a warning or partial-pass result.

In dry-run mode:

- DRY_RUN means static preflight succeeded and no child process was started;
- FAIL means a static or configuration failure occurred.

The result never depends on duration, wall-clock time, hostname, username, configuration mapping
order, locale, or raw child output.

---

## 12. Process Execution

### 12.1 Start requirements

After static preflight succeeds, the Runner executes checks one at a time in declared order. It
MUST NOT add parallel execution, background execution, a task graph, or automatic retries.

Each process MUST receive:

- the explicit argv vector plus the exact resolved executable path, with no second PATH lookup;
- a freshly revalidated bounded cwd;
- the constructed child environment;
- stdin connected to DEVNULL;
- binary stdout and stderr pipes;
- shell=False;
- close_fds=True or an equivalent native handle allowlist that inherits only the required
  stdin/stdout/stderr endpoints;
- platform-appropriate process-group setup from section 13.

The Runner MUST NOT use a POSIX shell, Windows command shell, pre-execution shell hook, external
command formatter, or implicit command-string parsing.

### 12.2 Process outcomes

For a normally reaped process:

- exit code 0 produces CheckStatus PASS and error_code null;
- a non-zero normal exit produces CheckStatus FAIL and error_code check_exit_nonzero;
- an abnormal platform termination that has no portable normal exit code produces CheckStatus ERROR,
  exit_code null, and error_code process_terminated;
- a process creation failure after preflight produces CheckStatus ERROR, exit_code null, and
  error_code process_spawn_failed or executable_not_found as appropriate.

The Runner MUST NOT include raw operating-system error text, signal numbers, command lines,
absolute executable locations, or platform diagnostics in a result.

After process creation, boundary failures take precedence over an observed child outcome in this
order:

1. timeout_termination_failed if a timed-out direct child cannot be reaped;
2. output_capture_failed if stream capture cannot be completed or accounted for safely;
3. check_timeout if the timeout occurred and the direct child was reaped;
4. process_terminated, check_exit_nonzero, or PASS according to the observed process outcome.

timed_out is true whenever the timeout deadline caused Runner-initiated termination, including an
ERROR result caused by termination or output-capture failure. This precedence gives each
CheckResult one unambiguous error_code without hiding a failed Runner boundary behind a child exit
code.

### 12.3 Sequential continuation

Once a real check process has been reaped, the Runner continues to the next preflight-valid check
even after a normal failure or a completed timeout. This policy gives one CI run a complete
sequential diagnostic result while retaining a finite upper time bound.

An unreaped timed-out process or unexpected internal Runner failure is exceptional: later checks
MUST be marked NOT_RUN and MUST NOT start because the process boundary is no longer known to be
safe.

---

## 13. Timeout and Termination

### 13.1 Timeout model

Every check has an effective timeout:

- default: 900 seconds;
- override: the validated check timeout_seconds value;
- minimum: 1 second;
- maximum: 3,600 seconds.

The timeout countdown begins only after the child process is successfully created. Configuration
loading, static preflight, and executable lookup are not charged to the check timeout.

If a check has not completed by its effective timeout, the Runner applies the platform termination
procedure. When the direct child is confirmed reaped, the result MUST preserve:

- status TIMEOUT;
- exit_code null;
- timed_out true;
- error_code check_timeout.

The process's eventual platform return code after Runner-initiated termination MUST NOT replace
this normalized timeout result. If the direct child cannot be confirmed reaped, section 13.4 is
the explicit exception: the status is ERROR and the error code is timeout_termination_failed.

### 13.2 POSIX behavior

On POSIX systems, the Runner MUST start each check in a new session or equivalent isolated process
group. On timeout it MUST:

1. send SIGTERM to the check process group;
2. allow up to five seconds for graceful group exit while reaping the direct child when possible;
3. send SIGKILL to that process group if it still exists, including when the direct child exited
   but a same-group descendant survived;
4. wait up to five further seconds for an unreaped direct child.

This is a bounded best-effort group termination policy, not a full process supervisor. A child that
creates a separate session can escape the group; trusted checks MUST NOT do that.

### 13.3 Windows behavior

On Windows, the Runner MUST create a new process group for the direct child. On timeout it MUST
attempt the platform-supported group break signal when available, then terminate the direct child,
wait up to five seconds, and force-kill the direct child if still necessary before a second
five-second wait.

Windows does not provide a portable standard-library guarantee that every descendant process will
be killed. The Runner MUST NOT claim process-tree termination on Windows. Trusted checks MUST NOT
detach descendants, and CI job isolation remains responsible for final cleanup outside this
Runner's scope.

### 13.4 Termination failure

If the direct child cannot be confirmed reaped after the termination procedure:

- the active check has status ERROR;
- timed_out is true;
- exit_code is null;
- error_code is timeout_termination_failed;
- all later planned checks have status NOT_RUN and error_code not_run_timeout_termination;
- the RunResult is FAIL with exit code 1;
- the Runner MUST NOT begin another check.

If the direct child is reaped, a TIMEOUT result is complete and later checks continue.

---

## 14. Output Handling

### 14.1 Stream isolation

Child stdout and stderr MUST be attached to separate binary pipes. Child bytes MUST NOT be inherited
by, streamed to, or mixed with the Runner's stdout or stderr.

This is mandatory in JSON mode. For simplicity and secret safety, it is also mandatory in text
mode in v0.2.

This stream isolation governs descriptors and handles the Runner passes to the child. It is not
same-user process isolation: on a permissive host, malicious code may attempt to signal the Runner
or open parent-process resources through operating-system facilities. A conforming CI controller
must therefore apply the strict exit-code and single-payload validation in section 6.2. Missing,
extra, or malformed output fails closed and is never accepted as a successful RunResult.

### 14.2 Bounded capture

For each check and each stream independently:

- the Runner retains at most 65,536 bytes;
- it MUST continue draining bytes after that cap so a full pipe cannot deadlock the child;
- bytes beyond the cap are discarded;
- the result records bytes_captured as the retained byte count from 0 through 65,536;
- truncated is true when at least one byte was discarded or the Runner had to close a stream before
  observing EOF.

The implementation MUST read stdout and stderr concurrently or use an equivalent mechanism that
cannot deadlock when one stream fills while the other remains active.

After the direct child is reaped, the Runner MUST allow at most one additional second for both
streams to reach EOF while it continues draining them. If a stream has not reached EOF at that
deadline, including because a surviving descendant still holds the pipe open, the Runner MUST
close its read endpoint, mark that stream truncated, and complete the CheckResult. Lack of EOF at
that bounded deadline is not by itself output_capture_failed.

An inability to drain or account for a stream safely is an output_capture_failed check error. The
child MUST still be reaped before the Runner continues or reports termination failure.

### 14.3 No raw child output in product output

The Runner MUST NOT include child stdout or stderr bytes, decoded child text, command arguments,
or command lines in:

- JSON output;
- text output;
- stable error-code strings;
- default files or artifacts created by the Runner.

The retained bytes exist only to enforce a bounded capture policy and calculate OutputSummary
metadata. They are discarded before the RunResult is emitted.

This rule deliberately avoids claiming a redaction algorithm can protect secrets. It also prevents
child output from contaminating JSON stdout. A future opt-in diagnostic artifact feature, if ever
designed, requires a separate security specification and is not part of v0.2.

### 14.4 Encoding

Child streams are treated as opaque bytes in v0.2. The Runner MUST NOT decode them as UTF-8 or any
other encoding. Invalid UTF-8 bytes therefore neither corrupt JSON nor create a decoding failure.

Runner-generated text and JSON are UTF-8. Canonical JSON emits Unicode without ASCII escaping and
terminates with one LF.

---

## 15. Data Models

### 15.1 Stable enums

RunMode values:

- execute;
- dry_run.

RunResult result values:

- PASS;
- FAIL;
- DRY_RUN.

CheckStatus values:

- PASS;
- FAIL;
- TIMEOUT;
- ERROR;
- PLANNED;
- NOT_RUN.

No other result or check status is valid in v0.2.

### 15.2 ExecutionPlan

ExecutionPlan is an internal validated model:

- lane: one fixed lane name;
- checks: ordered tuple of PlannedCheck values.

PlannedCheck contains:

- id: validated check ID;
- argv: validated tuple of literal strings;
- cwd: normalized repository-relative POSIX string;
- timeout_seconds: effective positive timeout.

argv is intentionally not serialized in Runner JSON. The trusted configuration is the reviewable
command-policy document; serializing command values would create an unnecessary secret-bearing
result channel.

### 15.3 OutputSummary

OutputSummary contains:

- bytes_captured: integer from 0 through 65,536;
- truncated: boolean indicating that the byte cap was exceeded or EOF was not observed before the
  bounded post-reap stream close.

It has no text, base64, replacement character, digest, pathname, or raw byte field.

### 15.4 CheckResult

CheckResult contains:

- id: check ID;
- cwd: normalized repository-relative cwd;
- timeout_seconds: effective timeout;
- status: one CheckStatus value;
- exit_code: integer or null;
- timed_out: boolean;
- stdout: OutputSummary;
- stderr: OutputSummary;
- error_code: stable error-code string or null.

Field invariants:

- PASS has exit_code 0, timed_out false, and error_code null.
- FAIL has a non-zero normal exit_code, timed_out false, and error_code check_exit_nonzero.
- TIMEOUT has exit_code null, timed_out true, and error_code check_timeout.
- ERROR has exit_code null unless a portable normal exit was observed before an output failure;
  it has a specific non-null stable error code. Its timed_out value is true exactly when the
  timeout deadline caused Runner-initiated termination.
- PLANNED has exit_code null, timed_out false, zero output metadata, and error_code null.
- NOT_RUN has exit_code null, timed_out false, zero output metadata, and a non-null stable reason.

CheckResult order is exactly the selected lane list order.

### 15.5 RunResult

RunResult contains:

- schema_version: exactly "1";
- kind: exactly "run";
- result: one RunResult result value;
- exit_code: process exit code for the Runner;
- mode: execute or dry_run;
- lane: fixed lane input;
- checks: ordered array of CheckResult values;
- errors: sorted, unique stable error-code array.

For a configuration or root failure that occurs before a plan exists, checks is empty. For a
preflight failure after a plan exists, checks includes each planned check as ERROR or NOT_RUN.

Durations, timestamps, hostnames, usernames, process IDs, random identifiers, absolute paths,
environment values, raw exception text, raw OS diagnostics, raw command values, and child output
are not RunResult fields.

Execution duration is not deterministic decision data. v0.2 does not serialize it. A future
execution-metadata field, if introduced, must remain separate from selection behavior and cannot
alter lane resolution or PASS/FAIL aggregation.

### 15.6 Stable error codes

Expected v0.2 error codes are limited to:

- repo_invalid;
- runner_config_unreadable;
- runner_config_path_invalid;
- runner_config_too_large;
- runner_config_invalid_yaml;
- runner_config_invalid_schema;
- environment_invalid;
- check_cwd_invalid;
- executable_not_found;
- executable_untrusted;
- process_spawn_failed;
- process_terminated;
- check_exit_nonzero;
- check_timeout;
- timeout_termination_failed;
- output_capture_failed;
- not_run_preflight;
- not_run_timeout_termination;
- not_run_internal;
- internal_error.

errors contains direct failure causes in sorted unique Unicode code-point order. Derivative
not_run codes appear in CheckResult where applicable but MUST NOT be added to errors when a more
specific direct cause explains why execution did not begin.

---

## 16. CLI Contract

### 16.1 Supported command

Runner v0.2 adds exactly this command family:

    reglane run --lane <lane> [--repo <path>] [--config <path>] [--dry-run] [--json]

The supported flags are:

- --lane: required fixed lane name: noop, docs, syntax, focused, or full;
- --repo: existing directory defining the repository boundary and default configuration location;
  defaults to the current directory;
- --config: Runner configuration file; defaults to reglane-run.yml under --repo;
- --dry-run: validate and emit the plan without starting a child process;
- --json: emit the canonical Runner JSON payload.

--config is supported because local users need an explicit policy-file selector and CI needs to
pass a separately materialized trusted base configuration. It is not a configuration-trust
assertion and it does not accept an implicit Git ref.

--repo is supported because the check workspace may be the PR head while --config is a distinct
trusted base checkout. Runner operation with a filesystem directory is permitted outside a Git
repository; the Runner does not perform Git discovery.

--dry-run is supported and has the no-child-process guarantee in section 11.3.

### 16.2 Unsupported flags and combined behavior

reglane run MUST NOT accept:

- --base;
- --head;
- --changed-file;
- --env;
- --shell;
- --parallel;
- --continue-on-failure;
- --config-ref;
- a positional command;
- a positional script.

Those values are parser-level invocation errors with exit code 2. The command MUST NOT silently
delegate to reglane select or infer a lane from repository state.

### 16.3 Text output

Text output is a compact Runner-owned summary. It MAY list lane, mode, check IDs, statuses,
normalized repository-relative cwd values, effective timeout values, normalized exit status, output
metadata, and stable error codes.

Text output MUST NOT include child output, argv values, command lines, absolute paths,
configuration paths, environment values, secret values, raw exception text, raw platform
diagnostics, timestamps, or host identity.

### 16.4 JSON output

For a successfully parsed reglane run invocation with --json, stdout MUST contain exactly one
canonical UTF-8 RunResult JSON object followed by one LF and no other stdout bytes. Child stdout
and stderr MUST NOT contaminate this channel.

Expected operational failures use JSON RunResult output. Parser-level errors may write a parser
diagnostic to stderr and JSON is not guaranteed before argument parsing succeeds.

---

## 17. JSON Contract

### 17.1 Canonical rendering

Runner JSON is independent from selection JSON v1. It is canonical UTF-8 JSON:

- Unicode is emitted without ASCII escaping;
- insignificant whitespace is omitted;
- one final LF terminates the object;
- top-level, CheckResult, and OutputSummary keys use the exact documented order;
- arrays preserve their documented order;
- errors is sorted and deduplicated by Unicode code point.

### 17.2 Top-level object

A RunResult JSON object contains exactly these fields in this order:

1. schema_version;
2. kind;
3. result;
4. exit_code;
5. mode;
6. lane;
7. checks;
8. errors.

schema_version is "1". kind is "run".

### 17.3 Check object

Each CheckResult JSON object contains exactly these fields in this order:

1. id;
2. cwd;
3. timeout_seconds;
4. status;
5. exit_code;
6. timed_out;
7. stdout;
8. stderr;
9. error_code.

Each stdout and stderr OutputSummary object contains exactly these fields in this order:

1. bytes_captured;
2. truncated.

### 17.4 Dry-run example

    {
      "schema_version": "1",
      "kind": "run",
      "result": "DRY_RUN",
      "exit_code": 0,
      "mode": "dry_run",
      "lane": "focused",
      "checks": [
        {
          "id": "config",
          "cwd": ".",
          "timeout_seconds": 120,
          "status": "PLANNED",
          "exit_code": null,
          "timed_out": false,
          "stdout": {"bytes_captured": 0, "truncated": false},
          "stderr": {"bytes_captured": 0, "truncated": false},
          "error_code": null
        },
        {
          "id": "unit",
          "cwd": ".",
          "timeout_seconds": 300,
          "status": "PLANNED",
          "exit_code": null,
          "timed_out": false,
          "stdout": {"bytes_captured": 0, "truncated": false},
          "stderr": {"bytes_captured": 0, "truncated": false},
          "error_code": null
        }
      ],
      "errors": []
    }

The example is formatted for readability. Canonical output has no insignificant spaces or line
breaks and ends in one LF.

### 17.5 Check failure example

    {
      "schema_version": "1",
      "kind": "run",
      "result": "FAIL",
      "exit_code": 1,
      "mode": "execute",
      "lane": "docs",
      "checks": [
        {
          "id": "config",
          "cwd": ".",
          "timeout_seconds": 120,
          "status": "FAIL",
          "exit_code": 1,
          "timed_out": false,
          "stdout": {"bytes_captured": 32, "truncated": false},
          "stderr": {"bytes_captured": 64, "truncated": false},
          "error_code": "check_exit_nonzero"
        }
      ],
      "errors": ["check_exit_nonzero"]
    }

The byte counts are execution metadata, not decision inputs. The payload contains no child output
body.

### 17.6 Prohibited JSON data

Runner JSON MUST NOT contain:

- an argv field;
- command strings or command-line renderings;
- child stdout or stderr text, bytes, base64, or digests;
- configuration contents or locations;
- absolute paths;
- full or partial environment dumps;
- secret values;
- hostname, username, process ID, parent process ID, random run ID, timestamp, or duration;
- raw exception, Git, shell, or platform diagnostic text.

The structure and ordering of a plan are deterministic for a fixed validated configuration and
lane. Actual process status and output metadata necessarily depend on the executed process and are
not promised to be byte-identical across separate executions.

---

## 18. Exit Codes

The Runner process exit codes are:

- 0: a successful execute-mode PASS or a successful dry-run DRY_RUN;
- 1: expected operational failure, including configuration failure, static preflight failure,
  missing executable, invalid cwd, check failure, timeout, or output-capture failure;
- 2: parser-level invocation failure, including unknown lane or unsupported flag;
- 3: unexpected internal Runner failure.

For a parsed --json invocation that reaches an unexpected internal failure, the Runner MUST emit a
RunResult with result FAIL, exit_code 3, and errors containing internal_error plus any
already-recorded direct failure codes that are safely known. Checks completed before the failure
remain recorded; checks not started are NOT_RUN with error_code not_run_internal.

The final exit code is never the arbitrary exit code of the last child command.

---

## 19. Failure Semantics

The following table is normative.

| Condition | Child processes | Check status behavior | Run result and exit | Stable direct error |
| --- | --- | --- | --- | --- |
| Invalid repository root | None | checks is empty | FAIL, 1 | repo_invalid |
| Invalid, missing, oversized, or malformed configuration | None | checks is empty | FAIL, 1 | corresponding runner_config code |
| Invalid lane or unsupported CLI syntax | None | no RunResult required | parser exit 2 | parser diagnostic only |
| Valid noop plan | Zero | checks is empty | PASS, 0 in execute mode; DRY_RUN, 0 in dry-run mode | none |
| Static environment or PATH preflight failure | None | every planned check ERROR | FAIL, 1 | environment_invalid |
| Static cwd or executable preflight failure | None | every affected check ERROR; every unaffected planned check NOT_RUN | FAIL, 1 | check_cwd_invalid, executable_not_found, or executable_untrusted |
| A cwd or executable boundary changes after static preflight | Only previously completed checks | affected check ERROR; later checks continue if the process boundary is intact | FAIL, 1 | check_cwd_invalid, executable_not_found, or executable_untrusted |
| Executable disappears or spawn fails after preflight | Only previously completed checks | affected check ERROR; later checks continue if process boundary is intact | FAIL, 1 | executable_not_found or process_spawn_failed |
| Check exits non-zero | Active check completes | active check FAIL; later checks continue | FAIL, 1 | check_exit_nonzero |
| Check timeout and direct child is reaped | Active check is terminated | active check TIMEOUT; later checks continue | FAIL, 1 | check_timeout |
| Timeout termination cannot reap direct child | Active child uncertain | active check ERROR; later checks NOT_RUN | FAIL, 1 | timeout_termination_failed |
| Stream handling cannot complete safely | Active child is reaped before result | active check ERROR; later checks continue if safe | FAIL, 1 | output_capture_failed |
| Unexpected Runner internal failure | No new child after detection | completed checks retained; remaining NOT_RUN | FAIL, 3 | internal_error |
| CI cannot establish base-config or trusted-binary provenance | Runner is not invoked | no RunResult substitutes for policy failure | CI job fails before run | CI integration policy failure |

No condition in this table may be converted to PASS by falling back to an empty plan, the
repository root cwd, a PR-controlled configuration, a shell command, or a full parent environment.

---

## 20. Cross-Platform Requirements

Runner v0.2 supports Python 3.11 and newer on Windows, macOS, and Linux.

### 20.1 Paths and cwd

- Configuration cwd values use repository-relative POSIX spelling on every platform.
- The Runner normalizes configuration separators before filesystem access and uses native path APIs
  only after validation.
- Absolute, drive-qualified, UNC, and traversal-like cwd values are invalid on every platform.
- Native case sensitivity is not used to weaken the resolved containment check.
- A symlink escape is invalid on every platform.

### 20.2 argv and executable lookup

- argv is a sequence of strings, not a shell command string, on every platform.
- Python's native subprocess argument handling is used with shell=False.
- Windows executable lookup uses the validated PATH and the Runner-fixed .COM;.EXE suffix set; it
  rejects .BAT, .CMD, and other script or file-association suffixes and MUST NOT invoke cmd.exe.
- POSIX executable lookup uses the validated PATH without a shell.
- A portable Runner configuration SHOULD invoke a trusted interpreter by bare name, for example
  python, and pass module or repository-relative test arguments separately.
- v0.2 has no platform conditional configuration. A configuration intended for all three platforms
  must use commands available on all three or be provided separately by the trusted invocation
  context.

### 20.3 Termination and exit normalization

- POSIX group termination follows section 13.2.
- Windows direct-process termination follows section 13.3.
- A timeout whose direct child is successfully reaped normalizes to TIMEOUT, null exit_code, and
  check_timeout regardless of the platform's post-termination return value. Failure to reap the
  direct child instead uses ERROR and timeout_termination_failed on every platform.
- Non-portable signal details are not serialized.

### 20.4 Encoding and output

- YAML and Runner-generated JSON use UTF-8.
- Unicode argv arguments are passed as native Python strings.
- Child output is handled as opaque bytes, so platform console encodings cannot corrupt JSON.
- JSON byte-order, key-order, status-name, and error-code contracts are identical across Windows,
  macOS, and Linux for the same fixture outcome.

---

## 21. Security Requirements

A conforming v0.2 implementation and its CI integration MUST satisfy all of the following:

1. Keep selection and execution separate. No Runner path may alter v0.1 lane selection.
2. Use a separate strict Runner configuration file; never reinterpret reglane.yml as executable
   policy.
3. Treat Runner configuration as code-equivalent authority. Do not execute a configuration whose
   provenance is untrusted for the privilege level of the job.
4. In CI, use the exact event base commit's Runner configuration and trusted Runner binary; never
   use the PR head Runner configuration for a privileged execution.
5. Ensure the workflow or controller and invocation inputs are trusted independently of the PR
   head, and execute PR code only in an ephemeral job with no secrets, write credentials, internal
   trust, or shared mutable state.
6. Do not execute PR code in a privileged pull_request_target or equivalent job.
7. Start child processes only with explicit argv, an exact resolved native executable,
   shell=False, and closed unrelated file descriptors or handles. Reject Windows batch and command
   script candidates.
8. Do not implement shell strings, shell interpolation, command substitution, script fields,
   environment expansion, or automatic command chaining.
9. Validate cwd lexical spelling and resolved containment. Reject symlink escape rather than
   resolving it into a valid external cwd.
10. Construct a minimal child environment and reject configuration-controlled environment values.
11. Validate PATH and resolve executables outside the untrusted repository before starting checks.
12. Use DEVNULL for stdin and bounded concurrent stdout/stderr draining, including a bounded
    post-reap EOF wait.
13. Never serialize or print raw child output, command arguments, environment values, secrets,
    absolute paths, raw exceptions, or host identity.
14. Apply a finite timeout to every check and fail closed when a timed-out direct child cannot be
    reaped.
15. Execute checks sequentially only. Do not add hidden parallel scheduling or retries.
16. Make configuration, cwd, executable, timeout, output, and process failures visible through
    stable result fields and non-zero Runner exit codes.
17. Do not make network calls, fetch remote configuration, contact SaaS services, publish
    artifacts, or collect telemetry as Runner behavior.
18. Do not represent the Runner as a sandbox or claim that running arbitrary trusted configuration
    is intrinsically safe.
19. Require the CI controller to validate the Runner process exit code and the one canonical
    RunResult payload; missing, malformed, contaminated, or inconsistent output fails closed.

---

## 22. Test Matrix

The implementation PR MUST add tests that cover the following matrix.

### 22.1 Configuration and plan construction

1. A valid single-check configuration loads and produces the expected lane plan.
2. Multiple checks in one lane preserve declared list order.
3. Reordering the checks mapping does not change the plan or canonical dry-run JSON.
4. Each fixed lane resolves only to its explicit list; no lane inherits another lane.
5. A check reused across two different lanes is valid and appears once in each corresponding plan.
6. A duplicate check ID in one lane is configuration-invalid.
7. An unknown lane check ID is configuration-invalid.
8. An unused check mapping is configuration-invalid.
9. noop has an empty plan and starts zero processes in execute and dry-run modes.
10. Every non-noop lane with an empty list is configuration-invalid.
11. Duplicate YAML keys, unknown top-level keys, unknown check keys, malformed YAML, non-string
    argv items, invalid IDs, invalid timeout values, oversized values, and unsupported feature keys
    fail closed.
12. reglane.yml continues to reject Runner command fields under v0.1 validation.

### 22.2 Process behavior

1. A valid helper executable that exits zero yields PASS, exit_code 0, and no error_code.
2. Multiple successful checks execute sequentially in declared order.
3. A normal non-zero exit yields one FAIL CheckResult, check_exit_nonzero, top-level FAIL, and
   later checks still execute.
4. A missing executable yields executable_not_found and no child process starts when discovered in
   static preflight.
5. An executable removed between preflight and spawn yields a per-check ERROR without raw platform
   text.
6. A check exceeding its timeout yields TIMEOUT, null exit_code, timed_out true, and
   check_timeout.
7. A check that spawns a normal group child is terminated according to POSIX group behavior where
   available.
8. A POSIX same-group descendant that ignores SIGTERM receives the post-grace SIGKILL even if the
   direct child has already exited.
9. A simulated unreaped termination failure stops later checks and uses
   timeout_termination_failed plus NOT_RUN markers.
10. An invalid cwd, missing cwd, absolute cwd, traversal cwd, and symlink-to-outside cwd fail
   closed.
11. A valid nested repository-relative cwd succeeds and is reported normalized.
12. A process cannot read interactive stdin from the Runner.
13. A cleanup failure preserves completed check records but changes the result to FAIL,
    internal_error, and exit code 3.

### 22.3 argv and injection resistance

1. A command expressed as one shell-like string is invalid because argv must be a list.
2. Shell metacharacters such as &&, ||, pipe, redirection, dollar-parentheses, semicolon, quote,
   and glob tokens are delivered as literal argv elements to a fixture helper.
3. The metacharacter fixture proves no shell side effect file is created.
4. Unicode executable arguments round-trip to the fixture helper without JSON corruption.
5. argv[0] values containing slash, backslash, drive syntax, UNC syntax, dot, dot-dot, or NUL are
   invalid.
6. A PATH entry inside the repository, a relative PATH entry, an empty PATH entry, and a symlinked
   executable resolving into the repository fail closed.
7. A valid trusted executable outside the repository is found on each supported platform.
8. Windows lookup rejects .bat and .cmd case-insensitively even when the parent PATHEXT includes
   them, and a metacharacter argument never reaches an implicit command interpreter.
9. Process creation uses the exact preflight-resolved executable rather than repeating PATH lookup.
10. A fixture handle or file descriptor unrelated to stdin/stdout/stderr is not inherited.

### 22.4 Environment and output

1. A fixture verifies that arbitrary parent variables, representative secret names, CI provider
   variables, and user-home pointers are absent from the child environment.
2. A fixture verifies that the isolated home and temporary variables point outside the repository
   without exposing their paths in results.
3. Configuration environment keys are rejected.
4. Child stdout and stderr do not appear in Runner text output or JSON output.
5. Child stdout and stderr byte counts up to the cap produce correct OutputSummary metadata.
6. Large output on either stream is drained, sets truncated true, and cannot deadlock the run.
7. Invalid UTF-8 output bytes do not cause a JSON decoding failure and are not serialized.
8. JSON output contains no complete environment value, raw child output, command value, or
   absolute path, including on failing checks.
9. A descendant that keeps a stream handle open cannot extend the bounded post-reap wait and causes
   truncated true without contaminating Runner output.

### 22.5 JSON and CLI contracts

1. The top-level JSON field set and field order match section 17 exactly.
2. CheckResult and OutputSummary field sets and field order match section 17 exactly.
3. Canonical dry-run output is byte-identical across repeated runs with fixed inputs.
4. Execute-mode JSON has one object plus one LF on stdout and no child-output contamination.
5. DRY_RUN is distinct from PASS.
6. A parsed expected failure emits a fail-closed JSON RunResult.
7. Parser errors return 2; expected operational failures return 1; unexpected failures return 3;
   successful execute and dry-run modes return 0.
8. --dry-run creates no sentinel child side effect, starts no helper process, and still validates
   cwd and executable lookup.
9. reglane run rejects selection flags and does not invoke selection collection.
10. Existing selection JSON fixtures remain byte-for-byte unchanged.
11. noop succeeds with zero checks even when PATH is absent, because no process preflight occurs.

### 22.6 CI trust-boundary tests

1. A two-checkout fixture proves that a PR-head reglane-run.yml with a sentinel command cannot
   alter a run whose --config points to the materialized exact-base configuration.
2. A fixture proves that a missing base configuration causes the CI wrapper path to fail rather
   than substitute the PR configuration.
3. A fixture or workflow contract proves that the trusted Runner binary is sourced from the base
   checkout or an immutable release, not the PR head.
4. A workflow contract rejects privileged pull_request_target execution against a PR workspace.
5. A workflow contract verifies explicit read-only permissions, no persisted checkout credentials,
   and no secret-bearing environment handoff to the untrusted Runner job.
6. A selection-policy contract verifies that the active Runner configuration path maps to full.
7. A workflow contract proves that the controller choosing the binary, configuration, workspace,
   lane, and PATH cannot be replaced by the PR head.
8. The CI fixture verifies that PR-controlled processes cannot modify the trusted Runner
   installation or PATH toolchain and that the job has no privileged or persistent trust surface.
9. A policy fixture rejects an unprotected or attacker-controlled base ref even when the event
   provides a syntactically valid base SHA.
10. A missing, failed, malformed, or PR-controlled selection payload cannot lower the lane or
    invoke the Runner.
11. An interpreter-based Runner import cannot resolve a PR-workspace package, startup hook, or
    user-controlled import path.
12. A missing, malformed, extra-byte-contaminated, or exit-code-inconsistent RunResult fails the
    CI job and cannot be accepted as PASS.

### 22.7 Cross-platform matrix

The full Runner suite, including a native helper executable fixture, MUST run on Windows, macOS,
and Linux. It MUST cover:

- valid check;
- multiple checks and stable ordering;
- lane mapping;
- noop;
- missing executable;
- non-zero exit;
- timeout;
- cwd success and traversal rejection;
- literal shell metacharacters;
- Unicode argv;
- stdout and stderr metadata;
- large-output truncation;
- JSON mode;
- dry-run;
- fail-closed failures;
- CI trusted-configuration fixture behavior.

Platform-specific termination limitations may be asserted differently, but the normalized
CheckResult and RunResult contract must remain the same.

---

## 23. Definition of Done

Runner v0.2 is ready for implementation-PR acceptance only when all of the following are true:

- docs/spec-v0.1.md is unchanged;
- the existing reglane select CLI, selection configuration schema, selection JSON v1, and
  self-dogfooding selection semantics remain unchanged and pass their pinned tests;
- Runner configuration is separate, strict, and cannot be accepted as a v0.1 selection file;
- reglane run accepts only the documented CLI contract;
- every child process uses argv, shell=False, DEVNULL stdin, bounded pipes, validated cwd, and the
  constructed environment, selects the exact preflight-resolved native executable, and closes
  unrelated file descriptors and handles;
- no shell-string, command-string, script, environment-overlay, optional-check, parallel, retry,
  DAG, remote-config, or hidden selection behavior exists;
- static preflight prevents partial execution when any planned cwd, PATH, or executable boundary is
  invalid;
- every check has a bounded timeout and normalized timeout semantics;
- dry-run demonstrably starts no child process;
- JSON field sets, field order, canonical encoding, status names, and error codes are pinned by
  contract tests;
- JSON and text outputs contain no raw child output, argv values, environment values, absolute
  paths, host values, secret values, or raw diagnostics;
- the CI two-checkout threat-model test proves that a PR configuration cannot replace the trusted
  base command plan, trusted controller, Runner binary, or PATH toolchain;
- CI lane input is fail-closed and the exact base commit belongs to an allowed protected base ref;
- the CI controller fails closed on missing, malformed, contaminated, or exit-code-inconsistent
  Runner output;
- a privileged PR event is never used to execute a PR workspace;
- unit, contract, integration, security, and Windows/macOS/Linux tests pass;
- formatter, linter, package build, artifact inspection, isolated wheel installation, installed
  entry-point smoke tests, deterministic output checks, failure-path leakage scans, and runtime
  dependency license review all pass;
- no runtime dependency beyond those explicitly reviewed for the implementation is added merely to
  execute commands;
- the implementation and documentation accurately state that the Runner is a trusted command
  executor, not a sandbox.

---

## 24. Future Work

The following are explicitly outside Runner v0.2 and must not be introduced as incidental
implementation work:

- remote execution;
- Docker or other container orchestration;
- distributed runners;
- plugins or reusable action packaging;
- arbitrary shell-script support;
- remote configuration;
- SaaS integration;
- AI command generation;
- secrets management;
- dependency graphs;
- SARIF;
- parallel execution;
- DAG scheduling;
- retries;
- optional checks or warning-only checks;
- configurable environment overlays;
- raw output artifact storage, redaction, or live log streaming;
- Git-reference configuration loading inside the Runner;
- sandboxing, network isolation, or robust cross-platform process-tree supervision.

Each future capability changes either the command authority, output privacy, trust boundary, or
execution model. It requires a separate architecture and security review before it can enter a
later specification.

---

## 25. Self-Consistency Constraints

This specification is internally consistent only if all of the following remain true:

- selection and execution are separate commands and separate configuration authorities;
- v0.1 selection behavior is unchanged;
- the exact check plan is explicit for every lane;
- command execution is argv-only with shell=False;
- Runner configuration provenance is a CI integration responsibility and is tied to an exact base
  commit in CI;
- PR head configuration, workflow code, and invocation values never control a privileged Runner
  execution;
- cwd, PATH, executable, output, and timeout boundaries fail closed;
- dry-run starts no child process;
- JSON remains a Runner-owned, secret-minimizing structured channel;
- the Runner makes no claim that arbitrary repository configuration or arbitrary repository code
  is safe to execute;
- scope remains a sequential local command executor rather than a workflow platform.
