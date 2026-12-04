"""Run and manage terraform"""
import gzip
from json import load
from os import environ, makedirs, path, symlink, unlink
from re import match
from shutil import copy
from subprocess import CalledProcessError, Popen, PIPE, STDOUT, run
from time import time
from .tfvars_cleaner import remove_unselected_tfvars_resources
from .timeline import Timeline

# Fallback to allow running python3 -m unittest
try:
    from utils import merge_two_dicts
except ImportError:
    from .utils import merge_two_dicts


class Terraformer:
    """The Terraformer class runs terraform to create and manage environments

    Keyword arguments:
    terraform_path - String with a path where the terraform code is
    maintf - String with the path where the main.tf file is
    backend - suma backend to be used
    variables - Dictionary with variables to be replaced at the main.tf
    output_file - String with the path to a file to store console output to the specified file
                  (False to avoid it)
    terraform_bin - path to terraform bin
    timings_file - String with the path to a file where the start and the end of the operation on each
                   resource are appended as JSON lines, with the time at which they were received
                   (None to avoid it)
    apply_summary - Print a summary at the end of an apply: slowest resources, time at the parallelism limit
    graph_file - String with the path to a file where the graph of the configuration is written before an apply,
                 gzipped if it ends in .gz (None to avoid it)
    """

    def __init__(self, terraform_path, maintf, backend, variables={}, output_file=False,
                 terraform_bin='/usr/bin/terraform', variables_description_file="", tfvars_files=[],
                 timings_file=None, apply_summary=True, graph_file=None):
        self.terraform_path = terraform_path
        self.maintf = maintf
        self.variables = variables or {}
        self.output_file = output_file
        self.terraform_bin = terraform_bin
        self.variables_description_file = variables_description_file
        self.tfvars_files = tfvars_files
        self.backend = backend
        self.graph_file = graph_file
        self.timings_file = timings_file
        self.apply_summary = apply_summary
        self.clock = time  # Replaced in the tests
        self.is_prepared = False  # Flag to check if the environment is prepared

    def prepare_environment(self):
        """Prepare the terraform environment by copying files and setting up symlinks."""
        if not self.is_prepared:
            copy(self.maintf, self.terraform_path + '/main.tf')
            if path.isfile(self.variables_description_file):
                copy(self.variables_description_file, self.terraform_path + '/variables.tf')
            # Use a new list to store processed filenames to avoid modifying the list while iterating
            processed_tfvars = []
            for tfvars_file in self.tfvars_files:
                destination = path.join(self.terraform_path, path.basename(tfvars_file))
                # Only copy if the source and destination are different files
                if path.abspath(tfvars_file) != path.abspath(destination):
                    copy(tfvars_file, self.terraform_path)
                processed_tfvars.append(path.basename(tfvars_file))
            # Update the class attribute with the list of local filenames
            self.tfvars_files = processed_tfvars
            # Only if we are using a folder with folder structure used by sumaform
            if path.exists('%s/backend_modules/%s' % (path.abspath(self.terraform_path), self.backend)):
                if path.islink('%s/modules/backend' % self.terraform_path):
                    unlink('%s/modules/backend' % self.terraform_path)
                symlink('%s/backend_modules/%s' % (path.abspath(self.terraform_path), self.backend),
                        '%s/modules/backend' % self.terraform_path)

            self.is_prepared = True  # Mark as prepared

    def init(self):
        """Run terraform init"""
        self.prepare_environment()  # Ensure environment is prepared
        return self.__run_command([self.terraform_bin, "init"])

    def taint(self, what):
        """Taint resources according to a regex

        Keywords arguments:
        what - A regex expression
        """
        self.prepare_environment()  # Ensure environment is prepared
        resources = self.__get_resources(what)
        for resource in resources:
            print(resource)
            self.__run_command([self.terraform_bin, "taint", "%s" % resource])

    def apply(self, parallelism=10, use_tf_resource_cleaner=False, tf_resources_to_keep=None, delete_all=False):
        """Run terraform apply after removing unselected resources from the tfvars.

        parallelism - Define the number of parallel resource operations. Defaults to 10 as specified by terraform.
        use_tf_resource_cleaner - Option to enable or disable the resource cleaner mechanism
        tf_resources_to_keep - List of minions to keep. If not minions are declared, all minions are going to be
                               removed.
        delete_all - Active action to delete proxy, monitoring-server or retail ( build and terminal minions)
        """
        self.prepare_environment()  # Ensure environment is prepared
        tf_resources_to_keep = tf_resources_to_keep or []

        if use_tf_resource_cleaner:
            processed_files = set()
            for tfvars_file in self.tfvars_files:
                basename = path.basename(tfvars_file)
                if basename not in processed_files:
                    target_file = path.join(self.terraform_path, basename)
                    if path.isfile(target_file):
                        remove_unselected_tfvars_resources(target_file, tf_resources_to_keep, delete_all)
                    processed_files.add(basename)

        command_arguments = [self.terraform_bin, "apply", "-auto-approve", f"-parallelism={parallelism}"]
        for file in self.tfvars_files:
            command_arguments.append(f"-var-file={file}")
        self.write_graph()
        timeline = Timeline(parallelism, self.timings_file, self.clock)
        try:
            result = self.__run_command(command_arguments, timeline=timeline)
        finally:
            timeline.close()
            # Also when the apply is interrupted: it is then that what did not finish is wanted
            if self.apply_summary:
                self.__write_lines(timeline.summary())
        return result

    def write_graph(self):
        """Write the graph of the configuration (the output of `terraform graph -type=plan`) to graph_file, if any

        It is what tells a dependency from a wait for a free slot when the time of a deployment is analysed. It is
        the structure of the configuration: it needs no value of the variables (and Terraform, unlike OpenTofu, does
        not accept -var-file for this command), and it is the same with or without them. It is gzipped when the name
        ends in .gz. It is a help to understand a deployment: when it cannot be made, a warning is printed and the
        deployment goes on.

        -type=plan is given because the default of Terraform changed: since version 1.7 or so it prints a simplified
        graph of the resources only, and OpenTofu (1.10 and 1.13 tried) still prints the one of -type=plan, which is
        also what Terraform prints with it, the same in every version (1.5.7, 1.9.8 and 1.17.3 tried).
        """
        if not self.graph_file:
            return
        command = [self.terraform_bin, "graph", "-type=plan", "-no-color"]
        try:
            # Only the standard output is the graph: the warnings of terraform are in the standard error
            result = run(command, cwd=self.terraform_path, env=merge_two_dicts(environ, self.variables), stdout=PIPE,
                         stderr=PIPE, universal_newlines=True, timeout=600, check=False)
            if result.returncode:
                raise CalledProcessError(result.returncode, command, stderr=result.stderr)
            makedirs(path.dirname(path.abspath(self.graph_file)), exist_ok=True)
            opener = gzip.open if self.graph_file.endswith('.gz') else open
            with opener(self.graph_file, 'wt', encoding='utf-8') as graph:
                graph.write(result.stdout)
            self.__write_lines([f"Graph of the configuration written to {self.graph_file}"])
        except Exception as error:  # a graph that cannot be made must not stop a deployment
            detail = (getattr(error, 'stderr', None) or '').strip().splitlines()
            self.__write_lines([f"WARNING: the graph of the configuration was not written to {self.graph_file}: "
                                f"{type(error).__name__}: {error}" + (f" ({detail[-1]})" if detail else "")])

    def destroy(self):
        """Run terraform destroy"""
        command_arguments = [self.terraform_bin, "destroy", "-auto-approve"]
        for file in self.tfvars_files:
            command_arguments.append("-var-file=%s" % file)
        self.__run_command(command_arguments)

    def get_hostname(self, resource):
        """Get a hostname for an instance from the tfstate file"""
        with open(self.terraform_path + '/terraform.tfstate', 'r', encoding='utf-8') as tf_state:
            j = load(tf_state)
            # This seems to be sumaform specific. I wonder if there is
            # a way of making this generic :-(
            value = j['outputs']['configuration']['value']
            if resource in value.keys():
                if 'hostnames' in value[resource].keys():
                    return value[resource]['hostnames'][0]
                if 'hostname' in value[resource].keys():
                    return value[resource]['hostname']
        return None

    def get_single_node_ipaddr(self):
        """Get the hostname for a single node from tfstate file"""
        with open(self.terraform_path + '/terraform.tfstate', 'r', encoding='utf-8') as tf_state:
            j = load(tf_state)
            # This seems to be sumaform specific. I wonder if there is
            # a way of making this generic :-(
            value = j['outputs']['configuration']['value']
            if 'ipaddrs' in value.keys():
                return value['ipaddrs'][0][0]
        return None

    def __get_resources(self, what=None):
        """Get a list of all resources from the tfstate file, or only
           some type of resources is used
        """
        if not path.isfile(self.terraform_path + '/terraform.tfstate'):
            return []
        # We should use the terraform.tf state file for this, but then we
        # would need a way more complicated code, as you can't get the
        # addresses from the file without transformations depending
        # on the resource type.
        all_resources = self.__run_command(
            [self.terraform_bin, "state", "list"], True)
        if not isinstance(all_resources, list):
            return []
        if not what:
            return all_resources
        filtered_resources = []
        for resource in all_resources:
            if match(what, resource):
                filtered_resources.append(resource)
        return filtered_resources

    def __write_lines(self, lines):
        """Print lines to the console and add them to the output file"""
        if not lines:
            return
        text = '\n'.join(lines) + '\n'
        print(text, end='', flush=True)
        if self.output_file:
            with open(self.output_file, 'a') as output_file:
                output_file.write(text)

    def __run_command(self, command, get_output=False, timeline=None):
        """Run an arbitary command locally. Optionally, store the output to a file.

        Every line is flushed as soon as it is received, to the console and to the file: if it is not, it
        reaches whatever reads the output (for example a CI) in blocks, long after it was written.
        If a timeline is given, the lines are also fed to it, at the moment they are received.
        """
        if get_output:
            output = []
            output_file = None
        else:
            output_file = open(self.output_file, 'a') if self.output_file else None
        try:
            process = Popen(command, stdout=PIPE, stderr=STDOUT, cwd=self.terraform_path,
                            universal_newlines=True, env=merge_two_dicts(environ, self.variables))
            for stdout_line in self.__run_command_iterator(process):
                if get_output:
                    output.append(stdout_line.rstrip())
                    continue
                # First, before writing: if the console or the file blocks, the line was received before
                if timeline:
                    timeline.feed(stdout_line)
                if output_file:
                    output_file.write(stdout_line)
                    output_file.flush()
                print(stdout_line, end='', flush=True)
            process.stdout.close()
            return_code = process.wait()
            if return_code:
                raise CalledProcessError(return_code, command)
            if get_output:
                return output
            return 0
        except CalledProcessError as error:
            return error.returncode
        finally:
            if output_file:
                output_file.close()

    def __run_command_iterator(self, process):
        """ Return data from running an arbitary command locally, merge stderr to stdout and work as an interator """
        for stdout_line in iter(process.stdout.readline, ""):
            yield stdout_line
